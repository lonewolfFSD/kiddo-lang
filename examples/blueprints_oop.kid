# Effortless Object-Oriented Programming with 'blueprint' & 'me'

blueprint Character:
    define setup(name, health = 100):
        me.name = name
        me.health = health

    define status():
        show("{me.name} -> {me.health} HP")

blueprint Wizard from Character:
    define setup(name, mana = 50):
        me.name = name
        me.health = 80
        me.mana = mana

    define cast_fireball(target):
        if me.mana >= 20:
            me.mana -= 20
            target.health -= 35
            show("{me.name} casts Fireball on {target.name}!")
        else:
            show("{me.name} is out of mana!")

hero = Wizard("Merlin")
goblin = Character("Goblin", health = 60)

hero.cast_fireball(goblin)
goblin.status()
