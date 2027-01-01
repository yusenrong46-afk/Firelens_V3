from __future__ import annotations

import asyncio

import httpx
import pytest
from firelens.domain import Layer, LayerState
from firelens.feeds import DrillSource, FeedError, LiveSource, SnapshotStore, read_features
from firelens.places import PlaceNotFound, Places


class Flaky(DrillSource):
    def __init__(self) -> None:
        super().__init__("drill")
        self.down: set[Layer] = set()
        self.calls = 0

    async def layer(self, layer: Layer):
        self.calls += 1
        await asyncio.sleep(0)
        if layer in self.down:
            raise FeedError("down")
        return await super().layer(layer)


def test_failure_goes_stale_then_unavailable_then_recovers() -> None:
    async def go() -> None:
        clock = [0.0]
        source = Flaky()
        store = SnapshotStore(source, 300, 1800, lambda: clock[0])
        assert (await store.get()).layers[Layer.EVACUATIONS].state is LayerState.OK
        source.down = {Layer.EVACUATIONS}
        clock[0] = 301
        s = await store.get()
        assert s.layers[Layer.EVACUATIONS].state is LayerState.STALE and s.records(Layer.EVACUATIONS)
        assert s.layers[Layer.FIRES].state is LayerState.OK
        clock[0] = 2200
        assert (await store.get()).missing() == [Layer.EVACUATIONS]
        source.down = set()
        clock[0] = 2221  # degraded snapshots retry after 20 s, not 300
        assert (await store.get()).missing() == []

    asyncio.run(go())


def test_concurrent_readers_share_one_fetch() -> None:
    async def go() -> None:
        source = Flaky()
        store = SnapshotStore(source, 300, 1800)
        await asyncio.gather(*(store.get() for _ in range(20)))
        assert source.calls == 3

    asyncio.run(go())


def test_unreadable_records_are_counted_not_hidden() -> None:
    good = DrillSource("drill")._data["layers"]["fires"]
    bad = {"type": "Feature", "geometry": None, "properties": {}}
    view = read_features(Layer.FIRES, [*good, bad], DrillSource("drill").now())
    assert view.skipped == 1 and len(view.records) == len(good) and view.unread == (None,)
    placed = read_features(Layer.FIRES, [*good, {**good[0], "properties": {}}], DrillSource("drill").now())
    assert placed.unread[0] is not None and placed.unread[0].geom_type == "Point"
    with pytest.raises(FeedError):
        read_features(Layer.FIRES, [bad], DrillSource("drill").now())


def test_live_source_pages_and_rejects_error_bodies() -> None:
    features = DrillSource("drill")._data["layers"]["fires"]

    def handler(request: httpx.Request) -> httpx.Response:
        if "Evacuation" in request.url.path:
            return httpx.Response(200, json={"error": {"code": 400}})
        at = int(request.url.params["resultOffset"])
        return httpx.Response(200, json={
            "features": features[at : at + 2], "properties": {"exceededTransferLimit": at + 2 < len(features)}})

    async def go() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = LiveSource(client)
            assert len((await source.layer(Layer.FIRES)).records) == len(features)
            with pytest.raises(FeedError):
                await source.layer(Layer.EVACUATIONS)

    asyncio.run(go())


def geocoder(*rows: tuple[str, int, str]) -> Places:
    body = {"features": [
        {"properties": {"fullAddress": n, "score": s, "matchPrecision": p}, "geometry": {"coordinates": [-120, 50]}}
        for n, s, p in rows]}
    return Places(httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))))


def test_places_never_guess() -> None:
    async def go() -> None:
        assert (await Places(None).resolve("Kelowna, BC")).label == "Kelowna"
        exact = await geocoder(("1 Main St", 99, "CIVIC_NUMBER"), ("9 Main St", 80, "CIVIC_NUMBER")).resolve("1 main")
        assert exact.exact
        # Scores as the real geocoder returned them on 2026-12-26: a town's own name is not "strong".
        town = await geocoder(("Naramata, BC", 74, "LOCALITY"), ("Penticton, BC", 62, "LOCALITY")).resolve("naramata")
        assert town.label == "Naramata, BC" and not town.exact
        with pytest.raises(PlaceNotFound) as twins:
            await geocoder(("Mill Bay, BC", 74, "LOCALITY"), ("Mill Bay in Gingolx, BC", 70, "LOCALITY")).resolve("Mill Bay")
        assert len(twins.value.candidates) == 2
        for rows in ([("Mill Bay", 95, "LOCALITY"), ("Mill Creek", 94, "LOCALITY")], [("Weak", 65, "LOCALITY")]):
            with pytest.raises(PlaceNotFound) as miss:
                await geocoder(*rows).resolve("mill")
            assert miss.value.candidates
        with pytest.raises(PlaceNotFound):
            await geocoder(("BC", 99, "PROVINCE")).resolve("atlantis")

    asyncio.run(go())
