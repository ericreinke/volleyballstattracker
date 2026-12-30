"""Volleyball Stat Tracker API handler (Python 3.12).

Single-table DynamoDB layout (TABLE_NAME):
  PK = "USER#<sub>"
  SK = "PLAYER#<playerId>"            -> saved roster player (used for dropdowns)
  SK = "TOURN#<tournId>"              -> tournament metadata
  SK = "GAME#<gameId>"                -> match metadata/grouping (NO rallies)
  SK = "SET#<setId>"                  -> standalone set containing rallies[] (optional gameId)
"""

from __future__ import annotations

import json
import os
import time
import uuid
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key

TABLE_NAME = os.environ["TABLE_NAME"]
_dynamodb = boto3.resource("dynamodb")
_table = _dynamodb.Table(TABLE_NAME)


class DecimalEncoder(json.JSONEncoder):
    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return int(obj) if obj % 1 == 0 else float(obj)
        return super().default(obj)


def _response(status: int, body: Any) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, cls=DecimalEncoder),
    }


def _now_ms() -> int:
    return int(time.time() * 1000)


def _new_id() -> str:
    return uuid.uuid4().hex[:16]


def _parse_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body")
    if not raw:
        return {}
    if isinstance(raw, str):
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Request body must be a JSON object.")
        return parsed
    raise ValueError("Unsupported request body format.")


def _strip_keys(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k not in ("PK", "SK")}


def _parse_set_number(raw: Any) -> int:
    try:
        n = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("setNumber must be a positive integer") from exc
    if n < 1 or n > 99:
        raise ValueError("setNumber must be between 1 and 99")
    return n


def _set_sk(game_id: str, set_number: int) -> str:
    return f"SET#{game_id}#{set_number:02d}"


def _query_prefix(pk: str, prefix: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    kwargs: dict[str, Any] = {
        "KeyConditionExpression": Key("PK").eq(pk) & Key("SK").begins_with(prefix),
    }
    while True:
        res = _table.query(**kwargs)
        items.extend(_strip_keys(it) for it in res.get("Items", []))
        last_key = res.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key
    return items


def _to_dynamo(value: Any) -> Any:
    """Convert floats to Decimal recursively for DynamoDB."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, list):
        return [_to_dynamo(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_dynamo(v) for k, v in value.items()}
    return value


def _standalone_set_item(
    pk: str,
    set_id: str,
    body: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = _now_ms()
    base = existing or {}
    rallies = body.get("rallies", base.get("rallies", []))
    current_rally = body.get("currentRally", base.get("currentRally", []))
    return _to_dynamo(
        {
            "PK": pk,
            "SK": f"SET#{set_id}",
            "entityType": "SET",
            "id": set_id,
            "gameId": body.get("gameId", base.get("gameId")),
            "tournamentId": body.get("tournamentId", base.get("tournamentId")),
            "setNumber": body.get("setNumber", base.get("setNumber")),
            "winner": body.get("winner", base.get("winner")),
            "teamNames": body.get("teamNames", base.get("teamNames", {"us": "Our Team", "opp": "Opponent"})),
            "players": body.get("players", base.get("players", [])),
            "video": body.get("video", base.get("video", {"url": "", "open": False, "layout": "split"})),
            "rallies": rallies if isinstance(rallies, list) else [],
            "currentRally": current_rally if isinstance(current_rally, list) else [],
            "createdAt": base.get("createdAt", body.get("createdAt") or now),
            "updatedAt": now,
        }
    )


def _game_item(pk: str, game_id: str, body: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    now = _now_ms()
    base = existing or {}
    return _to_dynamo(
        {
            "PK": pk,
            "SK": f"GAME#{game_id}",
            "entityType": "GAME",
            "id": game_id,
            "name": body.get("name", base.get("name")),
            "tournamentId": body.get("tournamentId", base.get("tournamentId")),
            "teamNames": body.get("teamNames", base.get("teamNames", {"us": "Our Team", "opp": "Opponent"})),
            "players": body.get("players", base.get("players", [])),
            "video": body.get("video", base.get("video", {"url": "", "open": False, "layout": "split"})),
            "createdAt": base.get("createdAt", body.get("createdAt") or now),
            "updatedAt": now,
        }
    )


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    claims = (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )
    sub = claims.get("sub")
    if not sub:
        return _response(401, {"error": "Unauthorized: missing verified sub claim"})

    pk = f"USER#{sub}"
    route_key = event.get("routeKey", "")
    path_params = event.get("pathParameters") or {}

    try:
        # ---- Auth smoke test ----
        if route_key == "GET /me":
            return _response(
                200,
                {
                    "sub": sub,
                    "email": claims.get("email"),
                    "name": claims.get("name"),
                },
            )

        # ---- Players ----
        if route_key == "GET /players":
            items = _query_prefix(pk, "PLAYER#")
            items.sort(key=lambda x: str(x.get("name", "")).lower())
            return _response(200, {"players": items})

        if route_key == "POST /players":
            body = _parse_body(event)
            name = str(body.get("name", "")).strip()
            if not name:
                return _response(400, {"error": "Player name is required"})
            player_id = str(body.get("id") or _new_id()).strip()
            now = _now_ms()
            item = {
                "PK": pk,
                "SK": f"PLAYER#{player_id}",
                "entityType": "PLAYER",
                "id": player_id,
                "name": name,
                "position": str(body.get("position", "")).strip(),
                "active": bool(body.get("active", True)),
                "createdAt": now,
                "updatedAt": now,
            }
            _table.put_item(Item=item)
            return _response(201, _strip_keys(item))

        if route_key == "PUT /players/{id}":
            player_id = path_params.get("id", "").strip()
            if not player_id:
                return _response(400, {"error": "Missing player id"})
            body = _parse_body(event)
            existing = _table.get_item(Key={"PK": pk, "SK": f"PLAYER#{player_id}"}).get("Item")
            if not existing:
                return _response(404, {"error": "Player not found"})
            item = {
                **existing,
                "name": str(body.get("name", existing.get("name", ""))).strip(),
                "position": str(body.get("position", existing.get("position", ""))).strip(),
                "active": bool(body.get("active", existing.get("active", True))),
                "updatedAt": _now_ms(),
            }
            if not item["name"]:
                return _response(400, {"error": "Player name is required"})
            _table.put_item(Item=item)
            return _response(200, _strip_keys(item))

        if route_key == "DELETE /players/{id}":
            player_id = path_params.get("id", "").strip()
            _table.delete_item(Key={"PK": pk, "SK": f"PLAYER#{player_id}"})
            return _response(200, {"deleted": player_id})

        # ---- Tournaments ----
        if route_key == "GET /tournaments":
            items = _query_prefix(pk, "TOURN#")
            items.sort(key=lambda x: x.get("date", "") or str(x.get("createdAt", "")), reverse=True)
            return _response(200, {"tournaments": items})

        if route_key == "POST /tournaments":
            body = _parse_body(event)
            name = str(body.get("name", "")).strip()
            if not name:
                return _response(400, {"error": "Tournament name is required"})
            tourn_id = str(body.get("id") or _new_id()).strip()
            now = _now_ms()
            item = {
                "PK": pk,
                "SK": f"TOURN#{tourn_id}",
                "entityType": "TOURNAMENT",
                "id": tourn_id,
                "name": name,
                "date": str(body.get("date", "")).strip(),
                "location": str(body.get("location", "")).strip(),
                "createdAt": now,
                "updatedAt": now,
            }
            _table.put_item(Item=item)
            return _response(201, _strip_keys(item))

        if route_key == "PUT /tournaments/{id}":
            tourn_id = path_params.get("id", "").strip()
            body = _parse_body(event)
            existing = _table.get_item(Key={"PK": pk, "SK": f"TOURN#{tourn_id}"}).get("Item")
            if not existing:
                return _response(404, {"error": "Tournament not found"})
            item = {
                **existing,
                "name": str(body.get("name", existing.get("name", ""))).strip(),
                "date": str(body.get("date", existing.get("date", ""))).strip(),
                "location": str(body.get("location", existing.get("location", ""))).strip(),
                "updatedAt": _now_ms(),
            }
            if not item["name"]:
                return _response(400, {"error": "Tournament name is required"})
            _table.put_item(Item=item)
            return _response(200, _strip_keys(item))

        if route_key == "DELETE /tournaments/{id}":
            tourn_id = path_params.get("id", "").strip()
            _table.delete_item(Key={"PK": pk, "SK": f"TOURN#{tourn_id}"})
            return _response(200, {"deleted": tourn_id})

        # ---- Standalone Sets (SK = SET#<setId>; NO automatic GAME creation) ----
        if route_key == "GET /sets":
            items = _query_prefix(pk, "SET#")
            items.sort(key=lambda x: x.get("updatedAt", 0), reverse=True)
            return _response(200, {"sets": items})

        if route_key == "POST /sets":
            body = _parse_body(event)
            set_id = str(body.get("id") or _new_id()).strip()
            item = _standalone_set_item(pk, set_id, body)
            _table.put_item(Item=item)
            return _response(201, _strip_keys(item))

        if route_key == "GET /sets/{id}":
            set_id = path_params.get("id", "").strip()
            item = _table.get_item(Key={"PK": pk, "SK": f"SET#{set_id}"}).get("Item")
            if not item:
                return _response(404, {"error": "Set not found"})
            return _response(200, _strip_keys(item))

        if route_key == "PUT /sets/{id}":
            set_id = path_params.get("id", "").strip()
            body = _parse_body(event)
            existing = _table.get_item(Key={"PK": pk, "SK": f"SET#{set_id}"}).get("Item")
            item = _standalone_set_item(pk, set_id, body, existing)
            _table.put_item(Item=item)
            return _response(200, _strip_keys(item))

        if route_key == "DELETE /sets/{id}":
            set_id = path_params.get("id", "").strip()
            _table.delete_item(Key={"PK": pk, "SK": f"SET#{set_id}"})
            return _response(200, {"deleted": set_id})

        # ---- Games (metadata & grouping only; rallies live in SET rows) ----
        if route_key == "GET /games":
            items = _query_prefix(pk, "GAME#")
            items.sort(key=lambda x: x.get("updatedAt", 0), reverse=True)
            return _response(200, {"games": items})

        if route_key == "GET /games/{id}":
            game_id = path_params.get("id", "").strip()
            item = _table.get_item(Key={"PK": pk, "SK": f"GAME#{game_id}"}).get("Item")
            if not item:
                return _response(404, {"error": "Game not found"})
            sets = _query_prefix(pk, f"SET#{game_id}#")
            sets.sort(key=lambda x: int(x.get("setNumber", 0)))
            return _response(200, {**_strip_keys(item), "sets": sets})

        if route_key == "POST /games":
            body = _parse_body(event)
            game_id = str(body.get("id") or _new_id()).strip()
            item = _game_item(pk, game_id, body)
            _table.put_item(Item=item)
            return _response(201, _strip_keys(item))

        if route_key == "PUT /games/{id}":
            game_id = path_params.get("id", "").strip()
            body = _parse_body(event)
            existing = _table.get_item(Key={"PK": pk, "SK": f"GAME#{game_id}"}).get("Item")
            item = _game_item(pk, game_id, body, existing)
            _table.put_item(Item=item)
            return _response(200, _strip_keys(item))

        if route_key == "DELETE /games/{id}":
            game_id = path_params.get("id", "").strip()
            # Cascade-delete all SET rows belonging to this game
            sets = _query_prefix(pk, f"SET#{game_id}#")
            with _table.batch_writer() as batch:
                batch.delete_item(Key={"PK": pk, "SK": f"GAME#{game_id}"})
                for s in sets:
                    sn = _parse_set_number(s.get("setNumber", 1))
                    batch.delete_item(Key={"PK": pk, "SK": _set_sk(game_id, sn)})
            return _response(200, {"deleted": game_id, "deletedSets": len(sets)})

        # ---- Sets (each set is its own row: SK = SET#<gameId>#<01..99>) ----
        if route_key == "GET /games/{gameId}/sets":
            game_id = path_params.get("gameId", "").strip()
            sets = _query_prefix(pk, f"SET#{game_id}#")
            sets.sort(key=lambda x: int(x.get("setNumber", 0)))
            return _response(200, {"sets": sets})

        if route_key == "GET /games/{gameId}/sets/{setNumber}":
            game_id = path_params.get("gameId", "").strip()
            set_number = _parse_set_number(path_params.get("setNumber"))
            item = _table.get_item(Key={"PK": pk, "SK": _set_sk(game_id, set_number)}).get("Item")
            if not item:
                return _response(404, {"error": "Set not found"})
            return _response(200, _strip_keys(item))

        if route_key == "PUT /games/{gameId}/sets/{setNumber}":
            game_id = path_params.get("gameId", "").strip()
            set_number = _parse_set_number(path_params.get("setNumber"))
            body = _parse_body(event)
            sk = _set_sk(game_id, set_number)
            existing = _table.get_item(Key={"PK": pk, "SK": sk}).get("Item")
            now = _now_ms()
            rallies = body.get("rallies", existing.get("rallies", []) if existing else [])
            current_rally = body.get("currentRally", existing.get("currentRally", []) if existing else [])
            item = _to_dynamo(
                {
                    "PK": pk,
                    "SK": sk,
                    "entityType": "SET",
                    "gameId": game_id,
                    "setNumber": set_number,
                    "winner": body.get("winner", existing.get("winner") if existing else None),
                    "rallies": rallies if isinstance(rallies, list) else [],
                    "currentRally": current_rally if isinstance(current_rally, list) else [],
                    "createdAt": existing.get("createdAt", now) if existing else now,
                    "updatedAt": now,
                }
            )
            _table.put_item(Item=item)
            # Touch parent GAME updatedAt if it exists
            game_existing = _table.get_item(Key={"PK": pk, "SK": f"GAME#{game_id}"}).get("Item")
            if game_existing:
                _table.update_item(
                    Key={"PK": pk, "SK": f"GAME#{game_id}"},
                    UpdateExpression="SET updatedAt = :u",
                    ExpressionAttributeValues={":u": now},
                )
            return _response(200, _strip_keys(item))

        if route_key == "DELETE /games/{gameId}/sets/{setNumber}":
            game_id = path_params.get("gameId", "").strip()
            set_number = _parse_set_number(path_params.get("setNumber"))
            _table.delete_item(Key={"PK": pk, "SK": _set_sk(game_id, set_number)})
            return _response(200, {"deleted": set_number, "gameId": game_id})

        return _response(404, {"error": f"Route not found: {route_key}"})

    except json.JSONDecodeError:
        return _response(400, {"error": "Invalid JSON body"})
    except ValueError as err:
        return _response(400, {"error": str(err)})
    except Exception as err:
        print(f"Unhandled error on {route_key}: {err}")
        return _response(500, {"error": "Internal server error"})
