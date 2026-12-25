import json
import sys

from pricing.freight import freight

origin, destination, kilograms, cubic_metres = sys.argv[1:5]
print(json.dumps(freight((origin, destination), float(kilograms), float(cubic_metres))))
