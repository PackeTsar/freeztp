# pylint: disable=missing-docstring, invalid-name
import logging
import sys

log = None
F_LEV = logging.CRITICAL
C_LEV = logging.WARNING
LOG_FILE = "!demo_logger.log"

def foo():
    old_lvl = change_console_logging(logging.DEBUG)
    log.info("foo: info")
    _ = change_console_logging(old_lvl)

def main():
    init_logging(log_file=LOG_FILE, file_level=F_LEV, console_level=C_LEV)
    # Visible message
    log.warning("main: warning")
    # Suppressed message
    log.info("main: info")
    foo()
    # No longer suppressed message
    log.info("main: info")

def change_console_logging(new_lvl):
    old_lvl = None
    for handler in log.handlers:
        if not isinstance(handler, logging.FileHandler):
            old_lvl = handler.level
            handler.setLevel(new_lvl)
    return old_lvl

def init_logging(log_file, file_level, console_level=None):
    """
    Start up and configure logging
        Parameters:
            log_file = Log file location
            file_level = Logging level for file logging
            console_level = Logging level for console logging
    """
    global log    # pylint: disable=global-statement
    # Create root logger object
    log = logging.getLogger()
    log.setLevel(logging.DEBUG)
    # Create formatter
    formatter = logging.Formatter(
        "%(asctime)s.%(msecs)03d %(levelname)s: %(module)s:%(funcName)s:"
        "%(lineno)s: %(message)s",
        "%Y-%m-%d %H:%M:%S"
    )

    # Create and configure file logging
    if file_level is not None:
        try:
            f_handler = logging.FileHandler(log_file)
        except PermissionError:
            print("FATAL: Permission Error: Cannot open log file. Ending program.")
            sys.exit()
        f_handler.setLevel(file_level)
        f_handler.setFormatter(formatter)
        log.addHandler(f_handler)

    # Create and configure console logging, if needed
    if console_level is not None:
        c_handler = logging.StreamHandler()
        c_handler.setLevel(console_level)
        c_handler.setFormatter(formatter)
        log.addHandler(c_handler)

if __name__ == "__main__":
    main()
