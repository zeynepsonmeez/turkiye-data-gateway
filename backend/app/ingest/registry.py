from app.ingest.adapters.afad import AfadQuakes
from app.ingest.adapters.tcmb import TcmbRates
from app.ingest.base import SourceAdapter

ADAPTERS: dict[str, SourceAdapter] = {
    adapter.name: adapter for adapter in (AfadQuakes(), TcmbRates())
}
