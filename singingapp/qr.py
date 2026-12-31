"""QR codes for short texts: byte mode, medium error correction, sizes 1 to 5."""

# size: (data bytes, correction bytes per block, blocks)
SIZES = {1: (16, 10, 1), 2: (28, 16, 1), 3: (44, 26, 1), 4: (64, 18, 2), 5: (86, 24, 2)}
MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: r * c % 2 + r * c % 3 == 0,
    lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0,
]


def _multiply(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a = a << 1 ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return result


def _correction(data, count):
    """Reed-Solomon check bytes."""
    generator, root = [1], 1
    for _ in range(count):
        longer = [*generator, 0]
        for i, value in enumerate(generator):
            longer[i + 1] ^= _multiply(value, root)
        generator, root = longer, _multiply(root, 2)
    rest = [*data, *[0] * count]
    for i in range(len(data)):
        lead = rest[i]
        for j, value in enumerate(generator):
            rest[i + j] ^= _multiply(value, lead)
    return rest[len(data) :]


def _codewords(text, size):
    capacity, check, blocks = SIZES[size]
    bits = f"0100{len(text):08b}" + "".join(f"{byte:08b}" for byte in text)
    bits += "0" * min(4, capacity * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i : i + 8], 2) for i in range(0, len(bits), 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(capacity - len(data))]
    each = capacity // blocks
    parts = [data[i * each : (i + 1) * each] for i in range(blocks)]
    checks = [_correction(part, check) for part in parts]
    return [b for column in zip(*parts) for b in column] + [b for column in zip(*checks) for b in column]


def _penalty(rows):
    """Long runs and solid squares are hard to scan."""
    total = 0
    for lines in (rows, list(zip(*rows))):
        for line in lines:
            run = 1
            for a, b in zip(line, [*line[1:], None]):
                if a == b:
                    run += 1
                    continue
                total += run - 2 if run >= 5 else 0
                run = 1
    for upper, lower in zip(rows, rows[1:]):
        for i in range(len(rows) - 1):
            total += 3 * (upper[i] == upper[i + 1] == lower[i] == lower[i + 1])
    return total


def encode(text: str) -> list[list[bool]]:
    """Rows of dark (True) and light squares, without the empty border."""
    data = text.encode()
    size = next((s for s, (capacity, *_) in SIZES.items() if len(data) <= capacity - 2), None)
    if size is None:
        raise ValueError("too long for a QR code")
    width = 17 + 4 * size
    grid = [[None] * width for _ in range(width)]

    def put(r, c, dark):
        if 0 <= r < width and 0 <= c < width:
            grid[r][c] = bool(dark)

    for top, left in ((0, 0), (0, width - 7), (width - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                ring = max(abs(r - 3), abs(c - 3))
                put(top + r, left + c, ring in (0, 1, 3))
    if size > 1:
        for r in range(-2, 3):
            for c in range(-2, 3):
                put(width - 7 + r, width - 7 + c, max(abs(r), abs(c)) != 1)
    for i in range(8, width - 8):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)

    def add_format(mask):
        value = mask  # medium correction is 00
        rest = value << 10
        for i in range(4, -1, -1):
            if rest >> (i + 10) & 1:
                rest ^= 0x537 << i
        code = (value << 10 | rest) ^ 0x5412
        for i in range(15):
            dark = code >> i & 1
            put(i if i < 6 else i + 1 if i < 8 else width - 15 + i, 8, dark)
            put(8, width - 1 - i if i < 8 else 7 if i == 8 else 14 - i, dark)
        put(width - 8, 8, True)

    add_format(0)
    free = [(r, c) for r in range(width) for c in range(width) if grid[r][c] is None]
    is_free = set(free)
    bits = iter("".join(f"{b:08b}" for b in _codewords(data, size)))
    upward, column = True, width - 1
    while column > 0:
        if column == 6:
            column -= 1
        for r in range(width - 1, -1, -1) if upward else range(width):
            for c in (column, column - 1):
                if (r, c) in is_free:
                    grid[r][c] = next(bits, "0") == "1"
        upward, column = not upward, column - 2

    plain, best = [row[:] for row in grid], None
    for number, mask in enumerate(MASKS):
        grid = [row[:] for row in plain]
        for r, c in free:
            grid[r][c] ^= mask(r, c)
        add_format(number)
        score = _penalty(grid)
        if best is None or score < best[0]:
            best = score, grid
    return best[1]


def svg(text: str) -> str:
    rows = encode(text)
    width = len(rows) + 8
    path = "".join(f"M{c + 4} {r + 4}h1v1h-1z" for r, row in enumerate(rows) for c, dark in enumerate(row) if dark)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {width}" shape-rendering="crispEdges">'
        f'<path fill="#fff" d="M0 0h{width}v{width}H0z"/><path d="{path}"/></svg>'
    )
