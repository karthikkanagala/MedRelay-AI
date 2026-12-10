from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models import (
    Facility,
    InventoryBatch,
    StockoutAlert,
    TransferProposal,
    TransportRoute,
)


def _build_facility_nodes(
    facilities: list[Facility],
    routes: list[TransportRoute],
    stock_by_fac: Dict[str, int],
    worst_sev: Dict[str, str],
    critical_count: Dict[str, int],
) -> tuple[List[Dict[str, Any]], bool]:
    graph = nx.DiGraph()
    for f in facilities:
        graph.add_node(f.facility_id, name=f.name, facility_type=f.facility_type)
    for r in routes:
        if r.available and r.authorized:
            graph.add_edge(r.from_facility_id, r.to_facility_id, weight=r.travel_hours, cost=r.fixed_trip_cost_inr)

    betweenness = nx.betweenness_centrality(graph) if graph.number_of_nodes() > 0 else {}
    lats = [f.latitude for f in facilities] or [16.5]
    lons = [f.longitude for f in facilities] or [81.5]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)
    lat_span = max(0.01, max_lat - min_lat)
    lon_span = max(0.01, max_lon - min_lon)

    nodes = [
        {
            "id": f.facility_id,
            "facility_id": f.facility_id,
            "name": f.name,
            "facility_type": f.facility_type,
            "area_type": f.area_type,
            "parent_facility_id": f.parent_facility_id,
            "access_difficulty_score": f.access_difficulty_score,
            "last_verified_date": f.last_verified_date.isoformat(),
            "usable_stock": stock_by_fac.get(f.facility_id, 0),
            "severity": worst_sev.get(f.facility_id, "LOW"),
            "at_risk_medicines": critical_count.get(f.facility_id, 0),
            "centrality": round(betweenness.get(f.facility_id, 0.0), 4),
            "position": {
                "x": round(((f.longitude - min_lon) / lon_span) * 900 + 60, 1),
                "y": round((1.0 - (f.latitude - min_lat) / lat_span) * 540 + 50, 1),
            },
        }
        for f in facilities
    ]
    connected = nx.is_weakly_connected(graph) if graph.number_of_nodes() > 0 else False
    return nodes, connected


def build_network_graph(db: Session, *, medicine_id: str | None = None) -> Dict[str, Any]:
    """F082: Build NetworkX topology + React Flow nodes/edges with live stock, risk status, and active transfers."""
    as_of = settings.sim_date
    facilities = list(db.scalars(select(Facility).order_by(Facility.facility_id)).all())
    routes = list(db.scalars(select(TransportRoute)).all())
    alerts = list(db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == as_of)).all())
    batches = list(db.scalars(select(InventoryBatch)).all())
    proposals = list(
        db.scalars(
            select(TransferProposal).where(TransferProposal.status.in_(["PROPOSED", "APPROVED", "RESERVED", "IN_TRANSIT"]))
        ).all()
    )

    if medicine_id:
        alerts = [a for a in alerts if a.medicine_id == medicine_id]
        batches = [b for b in batches if b.medicine_id == medicine_id]
        proposals = [p for p in proposals if p.medicine_id == medicine_id]

    stock_by_fac: Dict[str, int] = {}
    for b in batches:
        if b.quality_status == "usable" and b.expiry_date > as_of:
            stock_by_fac[b.facility_id] = stock_by_fac.get(b.facility_id, 0) + max(0, b.quantity - b.reserved_quantity)

    worst_sev: Dict[str, str] = {}
    sev_rank = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}
    critical_count: Dict[str, int] = {}
    for a in alerts:
        if sev_rank.get(a.severity, 0) > sev_rank.get(worst_sev.get(a.facility_id, "LOW"), 0):
            worst_sev[a.facility_id] = a.severity
        if a.severity in ("CRITICAL", "HIGH"):
            critical_count[a.facility_id] = critical_count.get(a.facility_id, 0) + 1

    nodes, graph_connected = _build_facility_nodes(facilities, routes, stock_by_fac, worst_sev, critical_count)
    active_route_flows: Dict[tuple[str, str], int] = {}
    for p in proposals:
        k = (p.from_facility_id, p.to_facility_id)
        active_route_flows[k] = active_route_flows.get(k, 0) + p.quantity

    demo_edges = {("F002", "F001"), ("F003", "F001"), ("F003", "F004"), ("F002", "F004")}
    parent_pairs = {(f.parent_facility_id, f.facility_id) for f in facilities if f.parent_facility_id}
    edges = []
    for r in routes:
        pair = (r.from_facility_id, r.to_facility_id)
        flow = active_route_flows.get(pair, 0)
        is_parent_edge = pair in parent_pairs
        if flow > 0 or pair in demo_edges or is_parent_edge or not r.available:
            edges.append(
                {
                    "id": r.route_id,
                    "source": r.from_facility_id,
                    "target": r.to_facility_id,
                    "distance_km": r.distance_km,
                    "travel_hours": r.travel_hours,
                    "fixed_trip_cost_inr": r.fixed_trip_cost_inr,
                    "capacity_units": r.capacity_units,
                    "cold_chain_capable": r.cold_chain_capable,
                    "available": r.available,
                    "authorized": r.authorized,
                    "active_transfer_qty": flow,
                    "is_parent_link": is_parent_edge,
                }
            )

    return {
        "as_of_date": as_of.isoformat(),
        "medicine_id": medicine_id,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "total_routes_in_db": len(routes),
        "graph_connected": graph_connected,
        "nodes": nodes,
        "edges": edges,
    }


def compute_facility_health_and_propagation(db: Session) -> Dict[str, Any]:
    """F084, F085, F088, F089: Facility Supply Health Score (0-100), comparison metrics, and regional shortage propagation timeline."""
    as_of = settings.sim_date
    facilities = db.scalars(select(Facility).order_by(Facility.facility_id)).all()
    alerts = db.scalars(select(StockoutAlert).where(StockoutAlert.as_of_date == as_of)).all()
    batches = db.scalars(select(InventoryBatch)).all()

    alerts_by_fac: Dict[str, List[StockoutAlert]] = {}
    for a in alerts:
        alerts_by_fac.setdefault(a.facility_id, []).append(a)

    expiring_14d_fac: Dict[str, int] = {}
    total_usable_fac: Dict[str, int] = {}
    for b in batches:
        if b.quality_status == "usable" and b.expiry_date > as_of:
            av = max(0, b.quantity - b.reserved_quantity)
            total_usable_fac[b.facility_id] = total_usable_fac.get(b.facility_id, 0) + av
            if (b.expiry_date - as_of).days <= 14:
                expiring_14d_fac[b.facility_id] = expiring_14d_fac.get(b.facility_id, 0) + av

    facility_health: List[Dict[str, Any]] = []
    timeline_by_day: Dict[int, Dict[str, Any]] = {
        d: {"day": d, "date": (as_of + dt.timedelta(days=d)).isoformat(), "facilities_at_risk": 0, "new_stockout_events": 0}
        for d in range(15)
    }

    for f in facilities:
        flist = alerts_by_fac.get(f.facility_id, [])
        crit = sum(1 for a in flist if a.severity == "CRITICAL")
        high = sum(1 for a in flist if a.severity == "HIGH")
        avg_prob = sum(a.stockout_probability_14d for a in flist) / max(1, len(flist))
        stale_days = (as_of - f.last_verified_date).days
        # Transparent facility health score (100 - risk penalty - staleness)
        health_score = round(max(0.0, min(100.0, 100.0 - crit * 6.0 - high * 2.5 - avg_prob * 25.0 - stale_days * 2.0)), 1)

        facility_health.append(
            {
                "facility_id": f.facility_id,
                "name": f.name,
                "facility_type": f.facility_type,
                "area_type": f.area_type,
                "parent_facility_id": f.parent_facility_id,
                "access_difficulty_score": f.access_difficulty_score,
                "usable_stock": total_usable_fac.get(f.facility_id, 0),
                "expiring_14d_units": expiring_14d_fac.get(f.facility_id, 0),
                "critical_alerts": crit,
                "high_alerts": high,
                "avg_stockout_prob_pct": round(avg_prob * 100.0, 1),
                "supply_health_score": health_score,
            }
        )

        # Propagation timeline: day each medicine is projected to hit stockout
        for a in flist:
            if a.expected_shortage_date:
                off = max(0, min(14, (a.expected_shortage_date - as_of).days))
                timeline_by_day[off]["new_stockout_events"] += 1
                for k in range(off, 15):
                    timeline_by_day[k]["facilities_at_risk"] += 1

    facility_health.sort(key=lambda x: x["supply_health_score"])
    return {
        "as_of_date": as_of.isoformat(),
        "facilities": facility_health,
        "propagation_timeline": list(timeline_by_day.values()),
    }
