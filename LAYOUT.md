# Panel layout contract

Core panels never move. Ship-specific panels and specials are appended after the core.

## Fixed core order

1. flight
2. shields
3. weapons
4. power
5. warnings
6. map

This order is the same in every ship layout and in Stream Deck / OpenDeck profiles. The core never shifts when the ship changes.

## Ship-specific panels

Anything that is not in the core list is appended after the core. Examples:

- Mining panels (Prospector, Golem)
- Cargo panels (Golem OX)
- Special action buttons (Mantis Quantum Snare + Dampen, Sabre Raven EMP, Sabre Raven EX Quantum Dampen)

These never insert into or reorder the core.

## Rule

If a new panel or button is added, it goes after the core. The core order stays fixed so a user does not have to relearn where engines, shields, or weapons are when they change ships.
