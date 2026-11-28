"""Built-in Official Registry of pure-KIDDO `.kid` packages for `kiddo pkg install`."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RegistryPackage:
    name: str
    version: str
    description: str
    source: str


OFFICIAL_PACKAGES: dict[str, RegistryPackage] = {
    "colors": RegistryPackage(
        name="colors",
        version="1.0.0",
        description="ANSI terminal colors, bold styling, and banners for KIDDO CLI apps.",
        source='''###
Official KIDDO Package: colors (v1.0.0)
###

ESC = from_char_code(27)
RESET = "{ESC}[0m"

define red(msg):
    return "{ESC}[91m{msg}{RESET}"

define green(msg):
    return "{ESC}[92m{msg}{RESET}"

define yellow(msg):
    return "{ESC}[93m{msg}{RESET}"

define blue(msg):
    return "{ESC}[94m{msg}{RESET}"

define magenta(msg):
    return "{ESC}[95m{msg}{RESET}"

define cyan(msg):
    return "{ESC}[96m{msg}{RESET}"

define bold(msg):
    return "{ESC}[1m{msg}{RESET}"

define banner(title):
    border = "=" * (title.length() + 6)
    return "{cyan(border)}\\n{cyan('==')} {bold(title)} {cyan('==')}\\n{cyan(border)}"
''',
    ),
    "algorithms": RegistryPackage(
        name="algorithms",
        version="1.0.0",
        description="Classic computer science algorithms: binary_search, merge_sort, prime_sieve, is_palindrome.",
        source='''###
Official KIDDO Package: algorithms (v1.0.0)
###

define binary_search(sorted_list, target):
    low = 0
    high = sorted_list.length() - 1
    repeat while low <= high:
        mid = (low + high) // 2
        val = sorted_list[mid]
        if val == target:
            return mid
        else if val < target:
            low = mid + 1
        else:
            high = mid - 1
    return -1

define _merge(left, right):
    out = []
    i = 0
    j = 0
    repeat while i < left.length() and j < right.length():
        if left[i] <= right[j]:
            out.push(left[i])
            i += 1
        else:
            out.push(right[j])
            j += 1
    repeat while i < left.length():
        out.push(left[i])
        i += 1
    repeat while j < right.length():
        out.push(right[j])
        j += 1
    return out

define merge_sort(items):
    n = items.length()
    if n <= 1:
        return items.copy()
    mid = n // 2
    left_part = merge_sort(items[0 to mid - 1])
    right_part = merge_sort(items[mid to n - 1])
    return _merge(left_part, right_part)

define is_palindrome(word):
    cleaned = word.lower().replace(" ", "")
    return cleaned == cleaned.reverse()

define prime_sieve(limit):
    if limit < 2:
        return []
    flags = [true] * (limit + 1)
    flags[0] = false
    flags[1] = false
    p = 2
    repeat while p * p <= limit:
        if flags[p]:
            multiple = p * p
            repeat while multiple <= limit:
                flags[multiple] = false
                multiple += p
        p += 1
    primes = []
    repeat 2 to limit as num:
        if flags[num]:
            primes.push(num)
    return primes
''',
    ),
    "geometry": RegistryPackage(
        name="geometry",
        version="1.0.0",
        description="2D geometry blueprints: Point, Rectangle, and Circle with area/perimeter/distance.",
        source='''###
Official KIDDO Package: geometry (v1.0.0)
###

use math

blueprint Point:
    define setup(x = 0, y = 0):
        me.x = x
        me.y = y

    define distance_to(other):
        return math.hypot(me.x - other.x, me.y - other.y)

blueprint Rectangle:
    define setup(width, height):
        me.width = width
        me.height = height

    define area():
        return me.width * me.height

    define perimeter():
        return 2 * (me.width + me.height)

blueprint Circle:
    define setup(radius):
        me.radius = radius

    define area():
        return math.pi * (me.radius ^ 2)

    define circumference():
        return 2 * math.pi * me.radius
''',
    ),
    "testing": RegistryPackage(
        name="testing",
        version="1.0.0",
        description="Lightweight unit testing toolkit (`TestSuite`) written in pure KIDDO.",
        source='''###
Official KIDDO Package: testing (v1.0.0)
###

blueprint TestSuite:
    define setup(name):
        me.name = name
        me.passed = 0
        me.failed = 0

    define equal(actual, expected, label = "check"):
        if actual == expected:
            me.passed += 1
        else:
            me.failed += 1
            show("  [FAIL] {label}: expected {expected}, got {actual}")

    define truthy(val, label = "check"):
        if val:
            me.passed += 1
        else:
            me.failed += 1
            show("  [FAIL] {label}: expected truthy value, got {val}")

    define summary():
        total = me.passed + me.failed
        show("[Suite: {me.name}] {me.passed}/{total} passed, {me.failed} failed.")
        return me.failed == 0
''',
    ),
    "ascii_art": RegistryPackage(
        name="ascii_art",
        version="1.0.0",
        description="ASCII boxes, headers, and console progress bars for KIDDO apps.",
        source='''###
Official KIDDO Package: ascii_art (v1.0.0)
###

define box(text_msg):
    n = text_msg.length()
    top = "+" + ("-" * (n + 2)) + "+"
    mid = "| " + text_msg + " |"
    return "{top}\\n{mid}\\n{top}"

define progress_bar(done, total, width = 20):
    ratio = 0 if total <= 0 else done / total
    if ratio > 1:
        ratio = 1
    filled = round(ratio * width)
    bar = ("#" * filled) + ("-" * (width - filled))
    pct = round(ratio * 100)
    return "[{bar}] {pct}%"
''',
    ),
}
