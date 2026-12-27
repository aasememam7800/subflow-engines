"""The constants the documents are generated from."""
ID = "fixture-engine"
VERSION = "1.0.0"
NAME = "conformance-fixture"
KIND = "transform"
OPERATIONS = ("transform",)

# The machine the fixture's measurement table was taken on. A fixture that
# publishes a cost without saying which machine measured it cannot be told from
# another machine's table, which is the defect c25 reports; carrying the identity
# is what makes the conformant case conformant rather than lucky.
HOST_IDENTITY = "6b3f1c9d2e4a5b70"
