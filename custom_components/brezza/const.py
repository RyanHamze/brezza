"""Constants for the Brezza integration."""

DOMAIN = "brezza"

ATTR_BOTTLE_ID = "bottle_id"
ATTR_SIZE = "size"
ATTR_TEMPERATURE = "temperature"
ATTR_WATER_ONLY = "water_only"

CONF_REFRESH_TOKEN = "refresh_token"

MIN_OUNCES = 2
MAX_OUNCES = 8

# The cloud reports a setting code, not a measured temperature.
TEMPERATURES = {0: "room", 1: "body", 2: "warm"}
