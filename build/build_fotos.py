#!/usr/bin/env python3
"""Arma data/fotos/galeria.json cruzando las fotos con la lista de salida.

Fotos: data/fotos/jugadores_con_foto.csv (una fila por foto, rondas 2 a 9).
IDs: data/fotos/lista_salida_fide.csv (listas de salida de chess-results,
     una fila por participante, con el FIDE ID oficial).

La clave es el FIDE ID. El cruce es nombre normalizado (mismos tokens, sin
importar el orden), federación y categoría. Si alguien no cierra de forma
única, el script se detiene: no se inventa un ID.
"""
from __future__ import annotations

import csv
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOTOS = ROOT / "data" / "fotos" / "jugadores_con_foto.csv"
LISTA = ROOT / "data" / "fotos" / "lista_salida_fide.csv"
PLAYERS = ROOT / "data" / "players"
OUT = ROOT / "data" / "fotos" / "galeria.json"
REV = ROOT / "build" / "fotos_revision.json"

FED_ES = {
    "ARG": "Argentina",
    "BOL": "Bolivia",
    "BRA": "Brasil",
    "CHI": "Chile",
    "COL": "Colombia",
    "ECU": "Ecuador",
    "PAR": "Paraguay",
    "PER": "Perú",
    "URU": "Uruguay",
    "VEN": "Venezuela",
}


def strip_accents(value: str) -> str:
    value = unicodedata.normalize("NFD", value or "")
    return "".join(c for c in value if unicodedata.category(c) != "Mn")


def tokens(value: str) -> tuple[str, ...]:
    value = strip_accents(value).lower().replace("'", "").replace("’", "")
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    return tuple(sorted(part for part in value.split() if part))


def titles_of(row: list | None) -> list[str]:
    if not row:
        return []
    found: list[str] = []
    for index in (3, 4):
        if len(row) > index and isinstance(row[index], str) and row[index].strip():
            title = row[index].strip()
            if title not in found:
                found.append(title)
    return found


def main() -> None:
    with FOTOS.open(newline="", encoding="utf-8") as handle:
        photo_rows = list(csv.DictReader(handle))
    with LISTA.open(newline="", encoding="utf-8") as handle:
        start_rows = list(csv.DictReader(handle))

    by_player: dict[tuple[str, str, str], list[tuple[str, str, str]]] = defaultdict(list)
    for row in start_rows:
        key = (tokens(row["nombre_cr"]), row["fed"].strip(), row["categoria"].strip())
        by_player[key].append((row["fide_id"].strip(), row["nombre_cr"].strip(), (row.get("titulo") or "").strip()))

    grouped: dict[tuple[str, str, str, str], list] = {}
    order: list[tuple[str, str, str, str]] = []
    for index, row in enumerate(photo_rows):
        key = (row["fed"].strip(), row["jugador"].strip(), row["categoria"].strip(), row["pais"].strip())
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append((index, row))

    shard_cache: dict[str, dict] = {}

    def fide_row(fide_id: str) -> list | None:
        number = int(fide_id)
        shard = f"{number % 1000:03d}"
        if shard not in shard_cache:
            path = PLAYERS / f"{shard}.json"
            shard_cache[shard] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return shard_cache[shard].get(str(number))

    players = []
    revision_rows = []
    missing = []
    ambiguous = []
    not_in_rating_list = []
    used: dict[str, str] = {}

    for fed, name, category, country in order:
        cands = by_player.get((tokens(name), fed, category), [])
        unique_ids = {item[0] for item in cands}
        if len(unique_ids) != 1:
            bucket = missing if not unique_ids else ambiguous
            bucket.append({"nombre": name, "fed": fed, "pais": country, "categoria": category, "candidatos": cands})
            continue
        fide_id, nombre_cr, titulo_salida = cands[0]
        if fide_id in used:
            ambiguous.append({
                "nombre": name,
                "fed": fed,
                "categoria": category,
                "fideId": fide_id,
                "tambien": used[fide_id],
            })
            continue
        used[fide_id] = name

        photos = []
        for index, row in grouped[(fed, name, category, country)]:
            photos.append({
                "_i": index,
                "round": int(row["ronda"].lstrip("R")),
                "table": row["mesa"].strip(),
                "color": row["color"].strip(),
                "driveId": row["drive_id"].strip(),
            })
        photos.sort(key=lambda item: (item["round"], int(item["table"]), item["_i"]))
        for item in photos:
            del item["_i"]

        rating = fide_row(fide_id)
        titles = titles_of(rating)
        if titulo_salida and titulo_salida not in titles:
            titles.append(titulo_salida)
        if rating is None:
            not_in_rating_list.append({
                "nombre": name,
                "fed": fed,
                "pais": country,
                "categoria": category,
                "fideId": fide_id,
                "nota": "Está en la lista de salida con este FIDE ID, pero no figura en la lista de ratings de noviembre 2026 que usa la app.",
            })

        players.append({
            "key": fide_id,
            "fideId": fide_id,
            "name": name,
            "fed": fed,
            "category": category,
            "titles": titles,
            "photos": photos,
        })
        revision_rows.append({
            "nombre": name,
            "nombreSalida": nombre_cr,
            "fed": fed,
            "pais": country,
            "categoria": category,
            "fideId": fide_id,
            "titulos": titles,
            "fotos": len(photos),
        })

    if missing or ambiguous:
        REV.write_text(json.dumps({
            "sinCoincidencia": missing,
            "ambiguos": ambiguous,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Cruce incompleto: sin coincidencia={len(missing)} ambiguos={len(ambiguous)}", file=sys.stderr)
        sys.exit(1)

    players.sort(key=lambda player: (FED_ES.get(player["fed"], player["fed"]), strip_accents(player["name"]).lower(), player["category"]))
    payload = {
        "event": {
            "title": "XXII Festival Sudamericano de la Juventud 2026",
            "place": "Santiago, Chile",
        },
        "players": players,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with_title = sum(1 for player in players if player["titles"])
    summary = {
        "fotosFuente": "data/fotos/jugadores_con_foto.csv",
        "idsFuente": "data/fotos/lista_salida_fide.csv",
        "listaRatings": "FIDE 11/2026",
        "participantesListaSalida": len(start_rows),
        "jugadores": len(players),
        "fotos": sum(len(player["photos"]) for player in players),
        "conId": len(players),
        "sinCoincidencia": [],
        "ambiguos": [],
        "conTitulo": with_title,
        "ausentesEnListaDeRatings": not_in_rating_list,
        "jugadoresDetalle": revision_rows,
    }
    REV.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"jugadores={summary['jugadores']} fotos={summary['fotos']} "
        f"conId={summary['conId']} sin=0 ambiguos=0 conTitulo={with_title} "
        f"ausentesEnRatings={len(not_in_rating_list)}"
    )


if __name__ == "__main__":
    main()
