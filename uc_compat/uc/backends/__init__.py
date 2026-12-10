from .local import LocalBackend
from .github import GitHubBackend
REGISTRY = {"local": LocalBackend, "github": GitHubBackend}
