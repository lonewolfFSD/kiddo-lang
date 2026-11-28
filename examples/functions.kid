# Functions & Recursion in KIDDO

define greet(person):
    show("Welcome to KIDDO, " + person + "!")

define square(n):
    return n ^ 2

define fibonacci(n):
    if n <= 1:
        return n
    return fibonacci(n - 1) + fibonacci(n - 2)

greet("Alex")
show("5 squared is:", square(5))
show("10th Fibonacci number is:", fibonacci(10))
