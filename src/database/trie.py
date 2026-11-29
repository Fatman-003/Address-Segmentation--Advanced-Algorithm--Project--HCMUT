from dataclasses import dataclass, field

from .models import DatabaseEntry


@dataclass(slots=True)
class TrieNode:
    # Non-root nodes store the entire incoming edge label (one or more words).
    tokens: tuple[str, ...] = ()
    children: dict[str, 'TrieNode'] = field(default_factory=dict)
    canonicals: tuple[str, ...] = ()


class WordTrie:
    """Build a word trie once, optionally compress it, then query read-only."""

    def __init__(self, entries: tuple[DatabaseEntry, ...], *, compress: bool = True):
        self._root = TrieNode()
        for entry in entries:
            self._insert(entry)
        if compress:
            self._compress()

    def _insert(self, entry: DatabaseEntry) -> None:
        node = self._root
        for word in entry.normalized.split():
            if word not in node.children:
                node.children[word] = TrieNode(tokens=(word,))
            node = node.children[word]
        node.canonicals += (entry.canonical,)

    def _compress(self) -> None:
        """Merge nonterminal unary paths. Never merge away a terminal node."""
        stack = list(self._root.children.values())
        while stack:
            node = stack.pop()
            label = list(node.tokens)
            while not node.canonicals and len(node.children) == 1:
                child = next(iter(node.children.values()))
                label.extend(child.tokens)
                node.canonicals = child.canonicals
                node.children = child.children
            node.tokens = tuple(label)
            stack.extend(node.children.values())

    def lookup(self, normalized: str) -> tuple[str, ...]:
        """Exact lookup; compare every token, including compressed edges."""
        words = normalized.split()
        node = self._root
        pos = 0
        while pos < len(words):
            child = node.children.get(words[pos])
            if child is None:
                return ()
            for token in child.tokens:
                if pos >= len(words) or words[pos] != token:
                    return ()
                pos += 1
            node = child
        return node.canonicals

    def node_count(self) -> int:
        """Diagnostic only; not used during requests."""
        count = 0
        stack = [self._root]
        while stack:
            node = stack.pop()
            count += 1
            stack.extend(node.children.values())
        return count
