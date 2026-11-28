###
KIDDO Phase 3 Showcase — "Make It Useful"
Demonstrates: Numbers, Text methods, Lists & Maps, Math, Imports,
Variadic Functions, Closures, Recursion, and Exception Handling.
###

from math use sqrt, gcd, is_prime, sin_deg
from "lib/stats_helper.kid" use grade_letter

# 1. Rich Numbers & String Manipulation (.method() chaining!)
hex_color = 0xFF
raw_title = "   welcome to kiddo phase 3!   "
clean_title = raw_title.trim().title().replace("Kiddo", "KIDDO")
show("{clean_title} (Max channel: {hex_color})")

# 2. Lists & Dictionaries (Maps)
scores = [88, 95, 79, 95, 100]
unique_sorted = scores.unique().sort()
show("Unique sorted scores:", unique_sorted)
show("Class average:", format_num(average(scores), 1), "| Median:", median(scores))

defaults = {"theme": "dark", "tab_size": 4}
user_prefs = defaults + {"author": "Alex", "tab_size": 4}
show("Merged config:", user_prefs.author, "| Missing key fallback:", user_prefs.get("font", "Fira Code"))

# 3. Mathematical Functions
show("sqrt(144) =", sqrt(144), "| gcd(48, 18) =", gcd(48, 18), "| 97 prime? ->", is_prime(97), "| sin(30 deg) =", sin_deg(30))

# 4. Variadic Functions, Closures & Deep Recursion
define summarize_student(name, *grades):
    avg = average(grades)
    return "{name}: avg {format_num(avg, 1)} ({grade_letter(avg)})"

show(summarize_student("Alex", 92, 96, 88))

define make_counter(start = 0):
    count = start
    define step_up():
        count += 1
        return count
    return step_up

next_id = make_counter(100)
show("Generated IDs:", next_id(), next_id(), next_id())

define sum_recursive(n):
    if n <= 0:
        return 0
    return n + sum_recursive(n - 1)

show("Recursive sum 1..200:", sum_recursive(200))

# 5. Structured Exception Handling with last_error()
try:
    bad = 10 / 0
catch err:
    info = last_error()
    show("Caught [{info.kind}] on line {info.line}: {err}")
