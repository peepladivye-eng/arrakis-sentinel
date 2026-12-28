from sentinel_integrity.engine import POLICIES
from sentinel_integrity.tape import write

for policy in POLICIES:
    print(policy, write(policy)["tape_hash"])
