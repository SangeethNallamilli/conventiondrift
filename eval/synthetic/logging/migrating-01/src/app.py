import logging


def run(value: str) -> None:
    print("site 1", value)
    print("site 2", value)
    print("site 3", value)
    print("site 4", value)
    print("site 5", value)
    print("site 6", value)
    logging.info("site 1 %s", value)
    logging.info("site 2 %s", value)
    logging.info("site 3 %s", value)
    logging.info("site 4 %s", value)
