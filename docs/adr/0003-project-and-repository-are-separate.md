# Project and Repository are separate, with one repository per project for now

A project today is exactly one version-controlled repository, so the two could be a single record. We decided to model Repository separately from Project from the start, while enforcing exactly one repository per project. Software projects sometimes span several repositories, and merging the concepts now would mean every item, branch and pull request reference has to be reworked to add a second repository later; the separate record costs almost nothing.

## Consequences

Nothing multi-repository is implemented. Items belong to a project; anything tied to version control (branches, pull requests, working copies) refers to a repository, not to the project.
