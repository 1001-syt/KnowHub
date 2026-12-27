"""Evidence classes are independent. A declaration or config proves no runtime state."""

from app.knowledge.static_facts import evidence

SECTIONS = {
    "declared": "declarations",
    "locked": "declarations",
    "entry": "declarations",
    "service": "deployments",
    "route": "deployments",
    "issue": "issues",
}


def classify(files, *, references=()):
    result = {"declarations": [], "references": [], "deployments": [], "issues": []}
    for record in evidence(files):
        result[SECTIONS[record["kind"]]].append(record)
    # Only a trusted, separately identified observation is a reference.
    # No upload or query parameter supplies annotations.
    for ref in references:
        version = files.get(ref["path"])
        if (
            ref["kind"] != "reference"
            or not version
            or version.id != ref["version_id"]
            or type(ref["line"]) is not int
            or ref["line"] < 1
        ):
            raise ValueError("invalid reference")
        result["references"].append(
            {key: ref[key] for key in ("kind", "name", "path", "line", "version_id", "ecosystem")}
        )
    return result
