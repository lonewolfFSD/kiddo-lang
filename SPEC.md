# KIDDO Language Specification (v1.0 — Complete Edition)

> **Tagline:** *Read it like English. Run anything for real.*  
> **File Extension:** `.kid`  
> **Encoding:** UTF-8

---

## 1. Identity & Design Philosophy

**KIDDO** is a human-first, general-purpose programming language designed so anyone can write their first program in 30 seconds — yet never hit a ceiling when building real algorithms, file automations, object-oriented apps, web APIs, or 2D games.

### Core Design Laws
1. **Zero Ceremonial Noise:** `num = ask("Enter number")` and `repeat 1 to num:` replace cryptic boilerplate.
2. **One Consistent Rule:** All calls use parentheses `name(...)`. All blocks start with `:` and use 4-space indentation.
3. **Plain-English Keywords:** `repeat`, `forever`, `each`, `choose`, `when`, `otherwise`, `define`, `blueprint`, `me`, `try`, `catch`, `always`, `use`, `nothing`.
4. **Batteries Included:** Built-in modules (`math`, `files`, `time`, `web`, `system`, `turtle`, `game`) let `.kid` programs run real-world workloads out of the box.

---

## 2. Source Files, Comments & Indentation

### 2.1 File Extension
- Source files use **`.kid`** (`main.kid`, `server.kid`). Compiled bytecode files (Phase 3) use **`.kidc`**.

### 2.2 Comments
- **Single-line comment:** `#` to the end of the line.
  ```kiddo
  # Player starting score
  score = 0
  ```
- **Multi-line / doc comment:** Enclosed between `###` delimiters.
  ```kiddo
  ###
  KIDDO Weather Bot
  Fetches live weather and saves a summary.
  ###
  ```

### 2.3 Indentation Rules
- Every block header ends with `:` followed by a newline and an indented block (`INDENT` / `DEDENT`).
- **Standard width:** **4 spaces** per level (no `end` keyword).
- **No mixed tabs/spaces:** Mixing tabs and spaces raises a clear `IndentationError` telling the author which line mixed them and suggesting 4 spaces.
- **Implicit line continuation:** Newlines inside `(...)`, `[...]`, and `{...}` are ignored so multi-line lists, maps, and argument lists read cleanly.
- **Blank and comment-only lines** never affect indentation levels.

---

## 3. Reserved Keywords (33 Total)

| Category | Keywords |
| :--- | :--- |
| **Values** | `true`, `false`, `nothing`, `me`, `current` |
| **Logic & Type** | `and`, `or`, `not`, `in`, `is` |
| **Branching** | `if`, `else`, `choose`, `when`, `otherwise` |
| **Loops** | `repeat`, `times`, `to`, `step`, `while`, `forever`, `each`, `as`, `stop`, `skip` |
| **Functions & OOP** | `define`, `return`, `blueprint`, `from` |
| **Errors & Modules** | `try`, `catch`, `always`, `fail`, `use` |

- Identifiers match `[a-zA-Z_][a-zA-Z0-9_]*` (case-sensitive; `snake_case` for variables/functions, `PascalCase` for `blueprint` names).

---

## 4. Variables & Rich Data Types

### 4.1 Assignment & Destructuring
```kiddo
name = "Alex"
age = 20
age += 1                 # Compound: +=, -=, *=, /=, //=, %=
x, y = [10, 20]          # List unpacking
```

### 4.2 Core Data Types (6 Types)

| Type | Syntax Examples | Capabilities |
| :--- | :--- | :--- |
| **`Number`** | `42`, `-7`, `3.14` | Unified 64-bit integer & float. Whole numbers format cleanly without `.0`. |
| **`Text`** | `"Hi {name}!"`, `'abc'`, `"""multi-line"""` | UTF-8 strings with `{expr}` interpolation, indexing `s[0]`, negative indexing `s[-1]`, and inclusive slicing `s[0 to 3]`. |
| **`Boolean`** | `true`, `false` | Logical truth values. |
| **`List`** | `[10, 20, 30]`, `[]` | Dynamic, mutable, 0-indexed sequence. Supports `items[-1]` and inclusive slicing `items[1 to 3]`. |
| **`Map`** | `{"name": "Alex", "hp": 100}`, `{}` | Ordered key-value dictionary. Supports both `user["name"]` and clean dot-access `user.name`! |
| **`Nothing`** | `nothing` | Represents absence of a value. |

*(Functions, Blueprints, Instances, and Modules are also first-class runtime values.)*

### 4.3 String Interpolation
Any expression inside `{...}` within double-quoted `"..."` or `"""..."""` text is automatically evaluated and converted to `Text`:
```kiddo
name = "Alex"
score = 95
show("Player {name} scored {score + 5} points!")
```
*(Use `\{` for a literal `{`, or single-quoted `'raw {text}'` to skip interpolation.)*

### 4.4 Inclusive Slicing (`start to end`)
Unlike Python's half-open `items[1:4]`, KIDDO uses the same inclusive `to` rule everywhere:
```kiddo
letters = ["a", "b", "c", "d", "e"]
show(letters[1 to 3])    # ["b", "c", "d"]
```

### 4.5 Smart `ask()` Input
`ask(prompt)` displays `prompt`, reads user input, and automatically parses:
- Clean integers (`^-?(0|[1-9]\d*)$`) -> `Number` (`"42"` -> `42`, while `"007"` stays `"007"` `Text`)
- Clean decimals (`^-?(0|[1-9]\d*)\.\d+$`) -> `Number` (`"3.5"` -> `3.5`)
- Everything else -> `Text`

---

## 5. Operators & Expressions

### 5.1 Mathematical Operators
| Operator | Meaning | Example | Result |
| :---: | :--- | :--- | :--- |
| `+` | Add / Concatenate (`Text` or `List`) | `5 + 3` / `[1] + [2]` / `"Hi " + 5` | `8` / `[1, 2]` / `"Hi 5"` |
| `-` | Subtract / Negate | `10 - 4` / `-x` | `6` |
| `*` | Multiply / Repeat `Text` | `6 * 7` / `"ha" * 3` | `42` / `"hahaha"` |
| `/` | True division | `10 / 4` / `10 / 2` | `2.5` / `5` |
| `//` | Floor division | `10 // 3` | `3` |
| `%` | Modulo (remainder) | `10 % 3` | `1` |
| `^` | Power (right-associative) | `2 ^ 3` | `8` |

### 5.2 Comparisons, Membership & Type Checks
- **Equality & Relational:** `==`, `!=`, `<`, `<=`, `>`, `>=`
- **Membership:** `item in collection`, `item not in collection` (works on `List`, `Map` keys, and `Text` substrings!)
- **Type Check:** `value is Number`, `value is Text`, `value is Boolean`, `value is List`, `value is Map`, `value is nothing`, or `hero is Player` (blueprint instance check), plus `is not`.
- **Logical:** `and`, `or`, `not` (only `false` and `nothing` are falsy).
- **Inline Conditional Expression:**
  ```kiddo
  label = "Adult" if age >= 18 else "Minor"
  ```

### 5.3 Precedence (Highest to Lowest)
1. `(expr)`, `[...]`, `{...}`, `x[i]`, `x[a to b]`, `x.prop`, `f(...)`
2. `^` *(right-associative)*
3. Unary `-`, `not`
4. `*`, `/`, `//`, `%`
5. `+`, `-`
6. `<`, `<=`, `>`, `>=`, `in`, `not in`, `is`, `is not`
7. `==`, `!=`
8. `and`
9. `or`
10. `a if cond else b`

---

## 6. Conditions & Multi-Way `choose`

### 6.1 `if` / `else if` / `else`
```kiddo
if age >= 18:
    show("Adult")
else if age >= 13:
    show("Teenager")
else:
    show("Child")
```

### 6.2 `choose` / `when` / `otherwise` (Clean Switch Matching)
Matches a value against one or more options per branch with no accidental fallthrough:
```kiddo
choose command:
    when "start", "run":
        show("Starting game...")
    when "quit", "exit":
        show("Goodbye!")
    otherwise:
        show("Unknown command: {command}")
```

---

## 7. Unified Loops & Repetition (`repeat`)

Every loop in KIDDO begins with `repeat`:

```kiddo
# 1. Counted loop ('current' is 1..5; optional 'as i')
repeat 5 times:
    show("Hello #{current}")

# 2. Inclusive range loop (default step +1; optional 'step S' and 'as name')
repeat 1 to num:
    show(current)

repeat 10 to 1 step -1 as countdown:
    show(countdown)

# 3. Conditional while loop
repeat while energy > 0:
    energy -= 10

# 4. Infinite loop (for games, servers, interactive menus)
repeat forever:
    cmd = ask("> ")
    if cmd == "quit":
        stop

# 5. Collection loop (Lists, Maps, Text)
repeat each fruit in ["apple", "banana", "mango"]:
    show(fruit)

repeat each key, val in user:
    show("{key} = {val}")
```

### Loop Controls
- `stop` — exits the innermost loop immediately.
- `skip` — skips to the next iteration of the innermost loop.

---

## 8. Functions, Defaults & Inline Functions

### 8.1 Named Functions (`define`)
Supports positional parameters, default values, recursion, and lexical closures:
```kiddo
define greet(name = "Friend", excited = true):
    ending = "!" if excited else "."
    show("Hello, {name}{ending}")

define factorial(n):
    if n <= 1:
        return 1
    return n * factorial(n - 1)

greet()
greet("Alex", excited = false)
```

### 8.2 Inline Anonymous Functions
Pass quick callbacks for sorting, filtering, timers, or web routes using `define(params): expr`:
```kiddo
nums = [1, 2, 3, 4]
doubled = map(nums, define(x): x * 2)
```

---

## 9. Object-Oriented Programming (`blueprint` & `me`)

KIDDO makes OOP effortless: no `__init__`, no `new` keyword, and no `self` cluttering method parameter lists. Inside any blueprint method, **`me`** automatically refers to the current instance!

```kiddo
blueprint Animal:
    define setup(name):
        me.name = name

    define speak():
        show("{me.name} makes a sound.")

blueprint Dog from Animal:
    define setup(name, breed):
        me.name = name
        me.breed = breed

    define speak():
        show("{me.name} the {me.breed} barks: Woof!")

pet = Dog("Buddy", "Golden Retriever")
pet.speak()
```

---

## 10. Friendly Error Handling (`try` / `catch` / `always` / `fail`)

Handle unexpected runtime failures gracefully or trigger custom errors with `fail(...)`:

```kiddo
define withdraw(balance, amount):
    if amount > balance:
        fail("Not enough funds!")
    return balance - amount

try:
    remaining = withdraw(100, 150)
    show("Remaining: {remaining}")
catch err:
    show("Problem: {err}")
always:
    show("Transaction finished.")
```
*(In `catch:`, the error variable name is optional — `catch:` works when you don't need `err`.)*

---

## 11. Modules & "Run Anything" Standard Library (`use`)

Import built-in batteries or other `.kid` files with `use`:
```kiddo
use math
use files
use "utils/helpers.kid" as helpers
```

### 11.1 Always-Available Prelude (No `use` Needed)
- **I/O:** `show(a, b, ...)`, `ask(prompt = "")`
- **Types:** `number(x)`, `text(x)`, `bool(x)`, `list(x)`, `type_of(x)`
- **Collections & Functional:** `length(x)`, `push(list, item)`, `pop(list)`, `insert(list, idx, item)`, `remove_at(list, idx)`, `keys(map)`, `values(map)`, `sort(list)`, `reverse(list)`, `map(list, fn)`, `filter(list, fn)`, `range_list(a, b, step = 1)`
- **Numbers & Random:** `min(...)`, `max(...)`, `sum(list)`, `abs(n)`, `round(n, digits = 0)`, `random(min, max)`, `pick(list)`
- **Text:** `upper(s)`, `lower(s)`, `trim(s)`, `split(s, sep = " ")`, `join(list, sep = "")`, `replace(s, old, new)`, `starts_with(s, prefix)`, `ends_with(s, suffix)`

### 11.2 Standard Built-in Modules
| Module | Key Functions & Capabilities |
| :--- | :--- |
| **`use math`** | `pi`, `e`, `sqrt(x)`, `sin(x)`, `cos(x)`, `tan(x)`, `floor(x)`, `ceil(x)`, `log(x)`, `clamp(x, lo, hi)` |
| **`use files`** | `read(path)`, `write(path, text)`, `append(path, text)`, `exists(path)`, `delete(path)`, `list_dir(path)`, `read_json(path)`, `write_json(path, value)` |
| **`use time`** | `wait(seconds)`, `now()` (ISO timestamp), `unix()` (epoch seconds), `clock()` (high-res timer) |
| **`use web`** | `get(url, headers = {})` (auto-parses JSON when applicable), `post(url, data, headers = {})`, `route(path, handler_fn)`, `serve(port = 8000)` |
| **`use system`** | `args` (CLI arguments list), `env(name, default = nothing)`, `run(command)` (executes OS command & returns `{code, output}`), `platform`, `exit(code = 0)` |
| **`use turtle`** | Visual logo graphics: `forward(px)`, `back(px)`, `left(deg)`, `right(deg)`, `color(name)`, `pen_up()`, `pen_down()`, `circle(r)`, `done()` |
| **`use game`** | Simple 2D canvas engine: `window(w, h, title)`, `open()`, `clear(color)`, `rect(x, y, w, h, color)`, `circle(x, y, r, color)`, `draw_text(msg, x, y, size, color)`, `key_down(key)`, `mouse_pos()`, `present(fps = 60)` |

---

## 12. Formal Grammar (EBNF — v1.0)

```ebnf
program        = { NEWLINE | statement } EOF ;

statement      = simple_stmt NEWLINE
               | compound_stmt ;

simple_stmt    = use_stmt
               | return_stmt
               | fail_stmt
               | "stop"
               | "skip"
               | assignment_or_expr ;

use_stmt       = "use" ( IDENT | TEXT ) [ "as" IDENT ] ;
return_stmt    = "return" [ expr ] ;
fail_stmt      = "fail" "(" expr ")" ;

assignment_or_expr
               = target_list ( "=" | "+=" | "-=" | "*=" | "/=" | "//=" | "%=" ) expr
               | expr ;
target_list    = postfix { "," postfix } ;

compound_stmt  = if_stmt
               | choose_stmt
               | repeat_stmt
               | func_def
               | blueprint_def
               | try_stmt ;

if_stmt        = "if" expr ":" block
                 { "else" "if" expr ":" block }
                 [ "else" ":" block ] ;

choose_stmt    = "choose" expr ":" NEWLINE INDENT
                 when_branch { when_branch }
                 [ "otherwise" ":" block ]
                 DEDENT ;
when_branch    = "when" expr { "," expr } ":" block ;

repeat_stmt    = "repeat" repeat_header ":" block ;
repeat_header  = "forever"
               | "while" expr
               | "each" IDENT [ "," IDENT ] "in" expr
               | expr "times" [ "as" IDENT ]
               | expr "to" expr [ "step" expr ] [ "as" IDENT ] ;

func_def       = "define" IDENT "(" [ param_list ] ")" ":" block ;
param_list     = param { "," param } ;
param          = IDENT [ "=" expr ] ;

blueprint_def  = "blueprint" IDENT [ "from" IDENT ] ":" NEWLINE INDENT
                 { func_def | NEWLINE }
                 DEDENT ;

try_stmt       = "try" ":" block
                 "catch" [ IDENT ] ":" block
                 [ "always" ":" block ] ;

block          = NEWLINE INDENT statement { statement } DEDENT ;

expr           = inline_if ;
inline_if      = or_expr [ "if" or_expr "else" inline_if ] ;
or_expr        = and_expr { "or" and_expr } ;
and_expr       = equality { "and" equality } ;
equality       = comparison { ( "==" | "!=" ) comparison } ;
comparison     = term { ( "<" | "<=" | ">" | ">=" | "in" | "not" "in" | "is" [ "not" ] ) term } ;
term           = factor { ( "+" | "-" ) factor } ;
factor         = unary { ( "*" | "/" | "//" | "%" ) unary } ;
unary          = ( "-" | "not" ) unary | power ;
power          = postfix [ "^" unary ] ;

postfix        = primary { call_suffix | index_suffix | member_suffix } ;
call_suffix    = "(" [ arg_list ] ")" ;
index_suffix   = "[" expr [ "to" expr ] "]" ;
member_suffix  = "." IDENT ;

arg_list       = arg { "," arg } ;
arg            = [ IDENT "=" ] expr ;

primary        = NUMBER
               | TEXT
               | "true" | "false" | "nothing" | "current" | "me"
               | lambda_expr
               | list_literal
               | map_literal
               | IDENT
               | "(" expr ")" ;

lambda_expr    = "define" "(" [ param_list ] ")" ":" expr ;
list_literal   = "[" [ expr { "," expr } [ "," ] ] "]" ;
map_literal    = "{" [ map_entry { "," map_entry } [ "," ] ] "}" ;
map_entry      = ( TEXT | IDENT ) ":" expr ;
```
