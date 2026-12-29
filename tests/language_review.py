"""Synthetic drafts. No pilot or independent sign-off. Labels are name, parent, anchor line."""

CASES = {
    "Scope.java": (
        b"""class North {
  void book() {}
}
// void fake() {}
class South {
  void book() {}
  void broken(
}
""",
        "a35cc7c1ca60b5893f425ff92dbc491a84b1724bc80c87dbfeb07a68a1d91190",
        [("North", "", 1), ("book", "North", 2), ("South", "", 5), ("book", "South", 6)],
    ),
    "Scope.go": (
        b"""package slots
type North struct{}
func (n North) book() {}
// func fake() {}
type South struct{}
func (s South) book() {}
func broken(
""",
        "bb010656d1f0b86f3f326ca7fcbbb9278ba664dfa8b62bd91344315fc10ea3de",
        [("North", "", 2), ("book", "North", 3), ("South", "", 5), ("book", "South", 6)],
    ),
}
