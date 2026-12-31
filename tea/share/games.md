# Games on Yutu

## The game store app

The game store app comes with Yutu once Yutu is installed on your computer. The USB version leaves it out to stay small. Open it from the app menu, or press **Open** next to it in the **Game stores** window. Sign in and install a game.

For games made for another system: in the app, open Settings > Compatibility and turn on the compatibility option for all titles.

If one of those games needs a newer version of the compatibility layer:

1. Open **Game stores** from the app menu. If **Extra compatibility** says "Not added yet", press **Add the game stores** and wait until it is done.
2. Press **Open** next to **Extra compatibility**.
3. In the tool that opens, press "Add version" and pick the newest one.
4. Close the game store app, open it again, and choose that version in the game's Properties > Compatibility.

## Three more game stores

Some game stores have no app for this system. Yutu adds a free open-source game launcher that connects to three more game stores.

1. First time only: open **Game stores** from the app menu and press **Add the game stores**. The first time it downloads about 1 GB and needs about 3 GB of free space. No password is needed, and the window shows how far it is.
2. Press **Open** next to "Three more game stores". Sign in to each store you use on the store's own page inside the launcher. Yutu never sees your password.
3. Pick a game and press Install. For games made for another system the launcher recommends a version of the compatibility layer and can download it for you. Use the one it recommends.
4. For the best speed, open the launcher's Settings > Game Defaults once. It counts for games you install later. Turn on its game mode option. On a laptop with two graphics chips, also turn on the option to run games on the dedicated graphics card. If you want to see how many pictures per second a game shows, turn on its FPS counter.

After a graphics driver update, open **Game stores** and press **Update the game stores**: the launcher needs a part that matches the driver.

To undo it all, press **Remove the launcher** in the same window. Your games and saves stay.

## Game mode

Game mode pauses the desktop effects and, when the computer is plugged in, gives games more power. It starts by itself when a game made for another system opens, unless you turned that off. For any other game, turn it on and off with **Game mode** in quick settings, or press SUPER + G.

Optional: the game store app can turn game mode on for one game by itself. Open the game's Properties > Launch options and put in this line. On a laptop with two graphics chips it also uses the faster one.

`yutu-game %command%`

## Games that will not run

Some online games block this system on purpose with their anti-cheat:

- Anti-cheat that runs deep inside the system (used by some big online games): these games do not run here at all.
- The two most common anti-cheat systems work here only if the game's maker switched support on. Many did, many did not.

Before buying an online multiplayer game, look it up on "Are We Anti-Cheat Yet" (areweanticheatyet.com), a community list of anti-cheat games and whether they run on this kind of system. For single-player games, search the web for player reports about the game on Linux. Some games work from one store but not from another.

Nothing here is a promise: a game update can break or fix support for this system at any time.
