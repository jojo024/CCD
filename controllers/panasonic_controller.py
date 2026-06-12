def translate(command):
    if command["type"] == "move":
        if command["action"] == "pan":
            return f"#P{command['value']}"
        elif command["action"] == "tilt":
            return f"#T{command['value']}"
        elif command["action"] == "zoom":
            return f"#Z{command['value']}"
    elif command["type"] == "color":
        return f"OSG:39:{command['value']}"

    raise ValueError(f"Unsupported command: {command}")
