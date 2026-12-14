from enum import Enum

class State(str, Enum):
    UNKNOWN="UNKNOWN"
    IDLE="IDLE"
    STARTING="STARTING"
    WASHING="WASHING"
    SPINNING="SPINNING"
    FINISH_PENDING="FINISH_PENDING"
    FINISHED="FINISHED"
    OFFLINE="OFFLINE"

DEFAULT_CONFIG = {"enabled": False, "calibration_id": None, "thresholds": {}}
