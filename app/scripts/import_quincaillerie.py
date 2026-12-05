"""Import du catalogue de la quincaillerie depuis le fichier Excel de gestion des stocks.

Usage (dans le conteneur backend, donc sur la base configurée par DATABASE_URL) :

    python -m app.scripts.import_quincaillerie /chemin/Quicaillerie.xlsx --dry-run   # simulation, rien n'est écrit
    python -m app.scripts.import_quincaillerie /chemin/Quicaillerie.xlsx             # import réel

Structure attendue de la feuille :
    « 1- ELECTRICITE »                 → catégorie (suivie de la ligne d'en-tête)
    « 2- Appareillages electriques »   → sous-catégorie
    code | nom | stock | prix achat | prix de vente 1 | prix de vente 2   → produit

Règles :
- Le prix affiché est le « Prix de vente 1 » ; s'il manque, le « Prix de vente 2 ».
- Sans aucun prix exploitable, le produit est importé MASQUÉ (prix 0) pour être complété dans le dashboard.
- Une mention écrite à côté du prix (« (500/ml) », « f/m ») est conservée dans la description.
- Relancer l'import met à jour les produits déjà importés (même code + même nom) au lieu de les dupliquer.
  Les photos et descriptions saisies dans le dashboard ne sont jamais écrasées.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field

from app.core.database import Base, SessionLocal, engine
from app.models import AuditLog, Category, Product, Subcategory
from app.scripts.xlsx_reader import read

HEADER = "code de l'article"
SECTION = re.compile(r"^\s*(\d{1,2})\s*-\s*([^\W\d_].{2,}?)\s*$")  # « 2- Plomberie », pas « 162-U »
NUMBER = re.compile(r"^\s*(\d[\d\s]*(?:[.,]\d+)?)\s*(.*)$")
PRETTY = {"electricite": "Électricité"}


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def pretty(name: str) -> str:
    name = clean(name)
    if name.isupper() and len(name) > 4:  # « ELECTRICITE » → « Electricite », « VPN » reste tel quel
        name = name.capitalize()
    name = PRETTY.get(name.lower(), name)
    return name[:1].upper() + name[1:]


def parse_price(raw: str) -> tuple[float | None, str]:
    """« 10000 (500/ml) » → (10000, '(500/ml)') ; « #REF! » ou vide → (None, '')."""
    raw = clean(raw)
    if not raw or raw.startswith("#"):
        return None, ""
    m = NUMBER.match(raw)
    if not m:
        return None, raw
    value = float(m.group(1).replace(" ", "").replace(",", "."))
    return value, clean(m.group(2))


def parse_stock(raw: str) -> int:
    try:
        return max(0, int(float(clean(raw).replace(",", "."))))
    except ValueError:
        return 0


@dataclass
class Row:
    reference: str | None
    name: str
    stock: int
    price: float | None
    price_2: float | None
    note: str


@dataclass
class Section:
    name: str
    subs: dict[str, list[Row]] = field(default_factory=dict)  # "" = sans sous-catégorie


def parse_sheet(rows: list[list[str]]) -> tuple[list[Section], list[str]]:
    sections: list[Section] = []
    skipped: list[str] = []
    current: Section | None = None
    sub = ""
    next_cat_no = 1
    last_sub_no = 0

    def is_header(i: int) -> bool:
        for r in rows[i + 1:i + 3]:
            if r and clean(r[0]).lower() == HEADER:
                return True
            if r and any(clean(c) for c in r):
                return False
        return False

    for i, r in enumerate(rows):
        cells = [clean(c) for c in r]
        if not any(cells) or cells[0].lower() == HEADER:
            continue
        filled = [c for c in cells if c]
        section = SECTION.match(cells[0]) if len(filled) == 1 else None
        if section:
            no, label = int(section.group(1)), section.group(2)
            # Catégorie = porte le numéro de la catégorie suivante ET (est suivie de l'en-tête de colonnes,
            # ou casse la numérotation des sous-catégories en cours). Sinon c'est une sous-catégorie.
            is_cat = no == next_cat_no and (
                is_header(i) or (current is not None and bool(current.subs) and no != last_sub_no + 1)
            )
            if is_cat or current is None:
                current = Section(pretty(label))
                sections.append(current)
                next_cat_no = no + 1
                sub, last_sub_no = "", 0
            else:
                sub, last_sub_no = pretty(label), no
                current.subs.setdefault(sub, [])
            continue
        name = cells[1] if len(cells) > 1 else ""
        if not name:
            if len(filled) > 1 or (filled and not re.fullmatch(r"[\w-]+", filled[0])):
                skipped.append(f"ligne {i + 1} : {r}")
            continue  # code seul = emplacement vide dans le fichier
        if current is None:
            skipped.append(f"ligne {i + 1} : produit avant toute catégorie : {name}")
            continue
        p1, note1 = parse_price(cells[4] if len(cells) > 4 else "")
        p2, note2 = parse_price(cells[5] if len(cells) > 5 else "")
        price = p1 if p1 is not None else p2
        note = " / ".join(dict.fromkeys(n for n in (note1, note2) if n))  # sans doublon
        current.subs.setdefault(sub, []).append(Row(
            reference=cells[0] or None,
            name=name,
            stock=parse_stock(cells[2] if len(cells) > 2 else ""),
            price=price,
            price_2=p2 if p1 is not None else None,
            note=note,
        ))
    return sections, skipped


def run(path: str, dry_run: bool) -> int:
    book = read(path)
    rows = max(book.values(), key=len)
    sections, skipped = parse_sheet(rows)

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    stats = dict(categories=0, subcategories=0, created=0, updated=0, hidden=0)
    try:
        for sec in sections:
            category = db.query(Category).filter(Category.name == sec.name).first()
            if not category:
                category = Category(name=sec.name)
                db.add(category)
                db.flush()
                stats["categories"] += 1
            total = sum(len(v) for v in sec.subs.values())
            print(f"\n■ {sec.name} — {total} produit(s)")
            for sub_name, products in sec.subs.items():
                subcategory = None
                if sub_name:
                    subcategory = (
                        db.query(Subcategory)
                        .filter(Subcategory.category_id == category.id, Subcategory.name == sub_name)
                        .first()
                    )
                    if not subcategory:
                        subcategory = Subcategory(name=sub_name, category_id=category.id)
                        db.add(subcategory)
                        db.flush()
                        stats["subcategories"] += 1
                    print(f"    › {sub_name} — {len(products)} produit(s)")
                elif products:
                    print(f"    (sans sous-catégorie) — {len(products)} produit(s)")
                for row in products:
                    q = db.query(Product).filter(Product.name == row.name)
                    q = q.filter(Product.reference == row.reference) if row.reference else q.filter(
                        Product.category_id == category.id)
                    product = q.first()
                    has_price = row.price is not None
                    values = dict(
                        reference=row.reference,
                        stock=row.stock,
                        price=row.price if has_price else 0,
                        price_2=row.price_2,
                        category_id=category.id,
                        subcategory_id=subcategory.id if subcategory else None,
                    )
                    if product:
                        for k, v in values.items():
                            setattr(product, k, v)
                        if not product.description and row.note:
                            product.description = f"Prix : {row.note}"
                        stats["updated"] += 1
                    else:
                        db.add(Product(
                            name=row.name,
                            description=f"Prix : {row.note}" if row.note else None,
                            is_active=has_price,
                            **values,
                        ))
                        stats["created"] += 1
                        if not has_price:
                            stats["hidden"] += 1

        db.add(AuditLog(
            user_name="Import Excel",
            action="create",
            entity_type="product",
            entity_label=f"Catalogue quincaillerie ({stats['created']} créés, {stats['updated']} mis à jour)",
        ))
        print("\n" + "─" * 60)
        print(f"Catégories créées      : {stats['categories']}")
        print(f"Sous-catégories créées : {stats['subcategories']}")
        print(f"Produits créés         : {stats['created']}  (dont {stats['hidden']} masqués faute de prix)")
        print(f"Produits mis à jour    : {stats['updated']}")
        if skipped:
            print(f"Lignes ignorées        : {len(skipped)}")
            for s in skipped:
                print("   -", s)
        if dry_run:
            db.rollback()
            print("\nSIMULATION : aucune donnée n'a été écrite (relancer sans --dry-run pour importer).")
        else:
            db.commit()
            print("\nImport terminé et enregistré.")
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Importe le catalogue quincaillerie depuis le fichier Excel.")
    parser.add_argument("fichier", help="chemin du fichier .xlsx")
    parser.add_argument("--dry-run", action="store_true", help="simulation : affiche le résultat sans rien écrire")
    args = parser.parse_args()
    sys.exit(run(args.fichier, args.dry_run))


if __name__ == "__main__":
    main()
