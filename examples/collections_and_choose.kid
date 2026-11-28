# Lists, Maps, Slicing & 'choose' Matching in KIDDO

# 1. Lists & Inclusive Slicing ('to')
fruits = ["apple", "banana", "cherry", "mango"]
show("First three:", fruits[0 to 2])
show("Last item:", fruits[-1])

if "mango" in fruits:
    show("We have mangoes!")

# 2. Maps with clean dot-access
player = {
    "name": "Alex",
    "level": 5,
    "coins": 120
}
player.coins += 30
show("{player.name} (Lv.{player.level}) has {player.coins} coins.")

# 3. Multi-way 'choose' matching
rank = ask("Enter grade (A, B, C, or F): ")

choose upper(rank):
    when "A":
        show("Outstanding!")
    when "B", "C":
        show("Solid work!")
    when "F":
        show("Let's try again!")
    otherwise:
        show("Unknown grade: {rank}")
