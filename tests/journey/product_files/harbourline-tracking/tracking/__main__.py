import json
import sys
from datetime import datetime

from tracking.eta import delay_event

sailing, told, new = sys.argv[1:4]
print(json.dumps(delay_event(sailing, datetime.fromisoformat(told),
                             datetime.fromisoformat(new))))
