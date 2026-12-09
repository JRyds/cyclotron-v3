"""The FIT module: takes in ride files from Garmin devices and keeps them with everything Garmin's SDK reads."""

NAME = "fit"
PURPOSE = "Store each athlete's FIT activity files unchanged, with every documented message decoded by Garmin's SDK"
DEPENDS_ON = ()
OWNS_TABLES = ("fit_files", "fit_messages")
