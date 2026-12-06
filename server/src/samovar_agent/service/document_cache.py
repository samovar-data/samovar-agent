"""A published document (the data catalog, the dashboard schema), loaded once per process and shared by the tools."""

from pydantic import BaseModel

from samovar_agent.ports.document import DocumentSource


class DocumentCache[M: BaseModel]:
    def __init__(self, source: DocumentSource[M]) -> None:
        self._source = source
        self._document: M | None = None

    @property
    def loaded(self) -> M | None:
        return self._document

    def __call__(self) -> M:
        if self._document is None:
            self._document = self._source.load()
        return self._document
