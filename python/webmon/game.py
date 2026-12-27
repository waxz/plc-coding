"""The games: the PLC runs them; this reads what to draw and passes on the player's input."""

# key -> (number the PLC knows it by, data block, single values, arrays with their length)
GAMES = {
    "rally": (1, "BoltRally_DB",
              ["phase", "stage", "youScore", "armScore", "points", "youY", "armY", "ballX", "ballY",
               "charge", "boosting", "boltX", "boltY", "rally"],
              {"bumperX": 4, "bumperY": 4, "bumperW": 4, "bumperH": 4}),
    "shift": (2, "NightShift_DB",
              ["phase", "stage", "lives", "points", "secondsLeft", "cameraX", "botX", "botY", "facing",
               "dashing", "fusesLeft", "worldWidth", "doorX"],
              {"platX": 16, "platY": 16, "platW": 16, "platH": 16, "fuseX": 5, "fuseY": 5,
               "droneX": 4, "droneY": 4, "ventX": 3, "ventOn": 3}),
    "reversi": (3, "Reversi_DB", ["phase", "lastMove", "yours", "plcs"], {"board": 64, "legal": 64}),
}
# inputs the page may send: name -> (lowest, highest), or None for an on/off value
INPUTS = {"targetY": (0, 240), "cell": (0, 63), "moveLeft": None, "moveRight": None, "jump": None, "dash": None}
BUTTONS = ("start", "boost")

NOT_LOADED = "Press “Load game into PLC”, or Connect if it is already there."


def names(key):
    if key not in GAMES:
        raise ValueError(f"unknown game {key}")
    _, block, values, arrays = GAMES[key]
    return ([f"{block}.{n}" for n in values]
            + [f"{block}.{n}[{i}]" for n, length in arrays.items() for i in range(length)])


def require(monitor, key):
    if monitor.link is None or names(key)[0] not in monitor.variables:
        raise ValueError(NOT_LOADED)


def state(monitor, key):
    """One read of the game's data block, turned into what the page draws."""
    require(monitor, key)
    try:
        values = monitor.read_many(names(key) + ["GameIn.paused"])
    except ValueError as error:
        if "Invalid address" not in str(error) and "not exist" not in str(error):
            raise
        raise ValueError("The PLC is not running these games: press “Load game into PLC”.") from None
    _, block, single, arrays = GAMES[key]
    result = {n: values[f"{block}.{n}"] for n in single}
    for n, length in arrays.items():
        result[n] = [values[f"{block}.{n}[{i}]"] for i in range(length)]
    result["paused"] = values["GameIn.paused"]
    return result


class Seat:
    """One page plays at a time: the last one the user touched. Several game pages left open
    would otherwise steer the same paddle."""

    def __init__(self):
        self.player = None

    def control(self, monitor, body):
        """body: player (an id per page), game, beat, and inputs or buttons when the user acted."""
        player = body.get("player")
        if not player or "game" not in body:
            raise ValueError("This game page is out of date: reload it (Ctrl+R).")
        key = body["game"]
        require(monitor, key)
        acted = any(name in body for name in INPUTS) or any(body.get(b) for b in BUTTONS)
        if acted or self.player is None:
            self.player = player
        if player != self.player:
            return {"playing": False}
        monitor.write("GameIn.active", str(GAMES[key][0]))
        monitor.write("GameIn.beat", str(int(body["beat"]) % 32000))
        for name, limits in INPUTS.items():
            if name in body:
                value = str(bool(body[name])).lower() if limits is None else str(
                    max(limits[0], min(limits[1], int(body[name]))))
                monitor.write(f"GameIn.{name}", value)
        for button in BUTTONS:
            if body.get(button):
                monitor.write(f"GameIn.{button}", "true")
        return {"playing": True}
