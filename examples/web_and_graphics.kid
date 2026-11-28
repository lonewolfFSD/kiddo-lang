# Run Anything: Web APIs, Mini Web Server & Visual Graphics

# --- Example A: Draw a Colorful Star with Turtle ---
use turtle

colors = ["red", "orange", "gold", "green", "blue"]
repeat 5 times as step_num:
    turtle.color(colors[step_num - 1])
    turtle.forward(150)
    turtle.right(144)

# --- Example B: 4-Line Web Server ---
# use web
# web.route("/", define(req): "Hello from KIDDO Web Server!")
# web.route("/ping", define(req): {"status": "ok", "language": "KIDDO"})
# web.serve(8000)
