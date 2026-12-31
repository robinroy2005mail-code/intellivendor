"""Pure-Python ISO/IEC 18004 QR Code SVG generator (Versions 1-9, EC Level M, Byte mode).

Zero external dependencies — works 100% offline during college viva presentations.
Produces crisp vector SVGs scannable by GPay, PhonePe, Paytm, BHIM, and phone cameras.
"""

from __future__ import annotations

# (data_codewords, ec_codewords_per_block, num_blocks_g1, data_cw_g1, num_blocks_g2, data_cw_g2, alignment_centers)
_VERSION_SPECS: dict[int, tuple[int, int, int, int, int, int, list[int]]] = {
    1: (16, 10, 1, 16, 0, 0, []),
    2: (28, 16, 1, 28, 0, 0, [6, 18]),
    3: (44, 26, 1, 44, 0, 0, [6, 22]),
    4: (64, 18, 2, 32, 0, 0, [6, 26]),
    5: (86, 24, 2, 43, 0, 0, [6, 30]),
    6: (108, 16, 4, 27, 0, 0, [6, 34]),
    7: (124, 18, 4, 31, 0, 0, [6, 22, 38]),
    8: (154, 22, 2, 38, 2, 39, [6, 24, 42]),
    9: (182, 22, 3, 36, 2, 37, [6, 26, 46]),
}

# GF(256) with primitive polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_encode(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    res = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _choose_version(byte_len: int) -> int:
    for ver in range(1, 10):
        data_cw = _VERSION_SPECS[ver][0]
        header_bits = 4 + (8 if ver < 10 else 16)
        max_bytes = (data_cw * 8 - header_bits) // 8
        if byte_len <= max_bytes:
            return ver
    raise ValueError(f"QR payload too long ({byte_len} bytes; max 180 bytes).")


def _encode_data(payload: bytes, ver: int) -> list[int]:
    spec = _VERSION_SPECS[ver]
    total_data_cw = spec[0]
    bits: list[int] = []

    def push(val: int, count: int) -> None:
        for i in range(count - 1, -1, -1):
            bits.append((val >> i) & 1)

    push(0b0100, 4)  # Byte mode indicator
    push(len(payload), 8 if ver < 10 else 16)
    for b in payload:
        push(b, 8)

    max_bits = total_data_cw * 8
    terminator = min(4, max_bits - len(bits))
    push(0, terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    cw = []
    for i in range(0, len(bits), 8):
        byte = 0
        for j in range(8):
            byte = (byte << 1) | bits[i + j]
        cw.append(byte)

    pad_bytes = (0xEC, 0x11)
    p_idx = 0
    while len(cw) < total_data_cw:
        cw.append(pad_bytes[p_idx % 2])
        p_idx += 1

    return cw


def _interleave(data_cw: list[int], ver: int) -> list[int]:
    _, ec_len, b1, c1, b2, c2, _ = _VERSION_SPECS[ver]
    blocks_d: list[list[int]] = []
    blocks_e: list[list[int]] = []
    pos = 0
    for _ in range(b1):
        blk = data_cw[pos:pos + c1]
        pos += c1
        blocks_d.append(blk)
        blocks_e.append(_rs_encode(blk, ec_len))
    for _ in range(b2):
        blk = data_cw[pos:pos + c2]
        pos += c2
        blocks_d.append(blk)
        blocks_e.append(_rs_encode(blk, ec_len))

    out: list[int] = []
    max_d = max(len(b) for b in blocks_d)
    for i in range(max_d):
        for blk in blocks_d:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_len):
        for eblk in blocks_e:
            out.append(eblk[i])
    return out


def _bch_format_bits(ec_level_bits: int, mask_id: int) -> int:
    data = (ec_level_bits << 3) | mask_id
    d = data << 10
    poly = 0b10100110111
    for i in range(14, 9, -1):
        if (d >> i) & 1:
            d ^= poly << (i - 10)
    return ((data << 10) | d) ^ 0b101010000010010


def _bch_version_bits(ver: int) -> int:
    d = ver << 12
    poly = 0b1111100100101
    for i in range(17, 11, -1):
        if (d >> i) & 1:
            d ^= poly << (i - 12)
    return (ver << 12) | d


def _build_matrix(ver: int, codewords: list[int]) -> list[list[int]]:
    size = 17 + 4 * ver
    grid = [[0] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_mod(r: int, c: int, val: int, is_res: bool = True) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = 1 if val else 0
            if is_res:
                reserved[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    on = dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                    set_mod(r, c, 1 if on else 0, True)
                else:
                    set_mod(r, c, 0, True)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Alignment patterns
    centers = _VERSION_SPECS[ver][6]
    for cr in centers:
        for cc in centers:
            if (cr <= 8 and cc <= 8) or (cr <= 8 and cc >= size - 9) or (cr >= size - 9 and cc <= 8):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    on = max(abs(dr), abs(dc)) in (0, 2)
                    set_mod(cr + dr, cc + dc, 1 if on else 0, True)

    # Timing patterns
    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        set_mod(6, i, val, True)
        set_mod(i, 6, val, True)

    # Dark module
    set_mod(4 * ver + 9, 8, 1, True)

    # Reserve format info strips
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Version info for v >= 7
    if ver >= 7:
        vbits = _bch_version_bits(ver)
        for i in range(18):
            bit = (vbits >> i) & 1
            a = size - 11 + (i % 3)
            b = i // 3
            set_mod(a, b, bit, True)
            set_mod(b, a, bit, True)

    # Place data bits in zig-zag order
    bits: list[int] = []
    for cw in codewords:
        for i in range(7, -1, -1):
            bits.append((cw >> i) & 1)

    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    grid[r][c] = bits[bit_idx] if bit_idx < len(bits) else 0
                    bit_idx += 1
        col -= 2
        upward = not upward

    def apply_mask_and_format(mask_id: int) -> list[list[int]]:
        m = [row[:] for row in grid]
        for r in range(size):
            for c in range(size):
                if reserved[r][c]:
                    continue
                if mask_id == 0:
                    inv = (r + c) % 2 == 0
                elif mask_id == 1:
                    inv = r % 2 == 0
                elif mask_id == 2:
                    inv = c % 3 == 0
                elif mask_id == 3:
                    inv = (r + c) % 3 == 0
                elif mask_id == 4:
                    inv = ((r // 2) + (c // 3)) % 2 == 0
                elif mask_id == 5:
                    inv = ((r * c) % 2 + (r * c) % 3) == 0
                elif mask_id == 6:
                    inv = (((r * c) % 2 + (r * c) % 3) % 2) == 0
                else:
                    inv = (((r + c) % 2 + (r * c) % 3) % 2) == 0
                if inv:
                    m[r][c] ^= 1

        # Format info for EC level M (0b00)
        fmt = _bch_format_bits(0b00, mask_id)
        for i in range(6):
            m[8][i] = (fmt >> (14 - i)) & 1
            m[size - 1 - i][8] = (fmt >> (14 - i)) & 1
        m[8][7] = (fmt >> 8) & 1
        m[8][8] = (fmt >> 7) & 1
        m[7][8] = (fmt >> 6) & 1
        for i in range(6):
            m[5 - i][8] = (fmt >> (5 - i)) & 1
        for i in range(8):
            m[8][size - 8 + i] = (fmt >> (7 - i)) & 1
        m[size - 7][8] = (fmt >> 8) & 1
        return m

    def penalty(mat: list[list[int]]) -> int:
        score = 0
        for r in range(size):
            run = 1
            for c in range(1, size):
                if mat[r][c] == mat[r][c - 1]:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run = 1
        for c in range(size):
            run = 1
            for r in range(1, size):
                if mat[r][c] == mat[r - 1][c]:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run = 1
        for r in range(size - 1):
            for c in range(size - 1):
                s = mat[r][c] + mat[r][c + 1] + mat[r + 1][c] + mat[r + 1][c + 1]
                if s in (0, 4):
                    score += 3
        return score

    best_mat = None
    best_pen = 10**9
    for mid in range(8):
        cand = apply_mask_and_format(mid)
        pen = penalty(cand)
        if pen < best_pen:
            best_pen = pen
            best_mat = cand
    return best_mat  # type: ignore


def qr_svg(text: str, scale: int = 6, border: int = 4) -> str:
    """Return a crisp, scannable ISO/IEC 18004 QR Code as an SVG string."""
    payload = text.encode("utf-8")
    ver = _choose_version(len(payload))
    data_cw = _encode_data(payload, ver)
    interleaved = _interleave(data_cw, ver)
    mat = _build_matrix(ver, interleaved)
    size = len(mat)
    dim = (size + border * 2) * scale
    rects = []
    for r in range(size):
        for c in range(size):
            if mat[r][c]:
                rects.append(f'<rect x="{(c + border) * scale}" y="{(r + border) * scale}" width="{scale}" height="{scale}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" shape-rendering="crispEdges" role="img" aria-label="UPI QR Code">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<g fill="#0f172a">{"".join(rects)}</g>'
        f'</svg>'
    )
