# Friendly Error Handling & File / JSON Automation
use files

todo_data = {
    "owner": "Alex",
    "tasks": ["Design KIDDO", "Build Interpreter", "Create IDE"]
}

try:
    files.write_json("todos.json", todo_data)
    loaded = files.read_json("todos.json")

    show("Tasks for {loaded.owner}:")
    repeat each task in loaded.tasks:
        show(" - {task}")
catch err:
    show("Could not save or read tasks: {err}")
always:
    show("File check complete.")
