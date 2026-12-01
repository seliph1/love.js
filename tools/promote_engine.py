#!/usr/bin/env python3
"""Promove uma build do canal de desenvolvimento para produção.

Copia os binários do motor (love.js / love.wasm) do diretório de origem para o
diretório de destino, recusa promoções no-op (build idêntica à que já está em
produção), guarda backup dos binários anteriores e registra a proveniência em
engines/manifest.json.

Uso:
    python tools/promote_engine.py                      # engines/12.0-dev -> engines/12.0
    python tools/promote_engine.py --dry-run
    python tools/promote_engine.py --from engines/12.0-dev --to engines/12.0
    python tools/promote_engine.py --allow-identical    # força uma promoção no-op

Zero dependências externas (apenas biblioteca padrão).
"""

import argparse
import datetime
import hashlib
import json
import os
import shutil
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST_PATH = os.path.join(ROOT_DIR, "engines", "manifest.json")
ENGINE_FILES = ("love.js", "love.wasm")


def _norm(path):
    return os.path.normpath(path.replace("\\", "/")).replace("\\", "/").strip("/")


def _abs(rel_dir):
    return os.path.join(ROOT_DIR, _norm(rel_dir))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_manifest():
    with open(MANIFEST_PATH, encoding="utf-8") as f:
        return json.load(f)


def _save_manifest(manifest):
    with open(MANIFEST_PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")


def _find_engine(manifest, rel_dir):
    target = _norm(rel_dir)
    for engine in manifest.get("engines", []):
        if _norm(engine.get("dir", "")) == target:
            return engine
    return None


def _hashes(directory, files=ENGINE_FILES):
    found = {}
    for name in files:
        path = os.path.join(directory, name)
        if os.path.exists(path):
            found[name] = _sha256(path)
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="Promove um motor do canal de desenvolvimento para produção.")
    parser.add_argument("--from", dest="source", default="engines/12.0-dev", help="diretório de origem")
    parser.add_argument("--to", dest="target", default="engines/12.0", help="diretório de destino")
    parser.add_argument("--allow-identical", action="store_true", help="permite promover build idêntica")
    parser.add_argument("--no-backup", action="store_true", help="não guarda backup dos binários anteriores")
    parser.add_argument("--dry-run", action="store_true", help="mostra o que seria feito, sem alterar nada")
    args = parser.parse_args(argv)

    if not os.path.exists(MANIFEST_PATH):
        print(f"[erro] manifesto não encontrado: {MANIFEST_PATH}", file=sys.stderr)
        return 1

    manifest = _load_manifest()
    source_dir, target_dir = _abs(args.source), _abs(args.target)
    source_engine = _find_engine(manifest, args.source)
    target_engine = _find_engine(manifest, args.target)

    if source_engine is None:
        print(f"[erro] {args.source} não está declarado em engines/manifest.json", file=sys.stderr)
        return 1
    if target_engine is None:
        print(f"[erro] {args.target} não está declarado em engines/manifest.json", file=sys.stderr)
        return 1
    if not os.path.isdir(source_dir):
        print(f"[erro] origem inexistente: {source_dir}", file=sys.stderr)
        print("       Gere a build local com tools/build_engine_windows.bat.", file=sys.stderr)
        return 1

    missing = [n for n in ENGINE_FILES if not os.path.exists(os.path.join(source_dir, n))]
    if missing:
        print(f"[erro] arquivos ausentes em {args.source}: {', '.join(missing)}", file=sys.stderr)
        return 1

    source_hashes = _hashes(source_dir)
    target_hashes = _hashes(target_dir)
    identical = bool(target_hashes) and all(
        source_hashes.get(name) == target_hashes.get(name) for name in ENGINE_FILES
    )

    print(f"origem : {args.source} ({source_engine['id']}, {source_engine.get('status', '?')})")
    print(f"destino: {args.target} ({target_engine['id']}, {target_engine.get('status', '?')})")
    for name in ENGINE_FILES:
        print(f"  {name:10s} {source_hashes[name]}")

    if identical:
        print("\n[aviso] a build de origem é idêntica à que já está em produção — nada a promover.")
        if not args.allow_identical:
            print("        Use --allow-identical se realmente quiser regravar a proveniência.")
            return 2

    if args.dry_run:
        print("\n[dry-run] nenhum arquivo foi alterado.")
        return 0

    # Backup dos binários atuais (o git também serve de histórico, mas um backup
    # local evita depender de commits ao alternar builds grandes).
    if target_hashes and not args.no_backup:
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_dir = os.path.join(ROOT_DIR, "build_love12", "previous", stamp)
        os.makedirs(backup_dir, exist_ok=True)
        for name in target_hashes:
            shutil.copy2(os.path.join(target_dir, name), os.path.join(backup_dir, name))
        print(f"\nbackup : build_love12/previous/{stamp}/")

    os.makedirs(target_dir, exist_ok=True)
    for name in ENGINE_FILES:
        shutil.copy2(os.path.join(source_dir, name), os.path.join(target_dir, name))

    promoted_at = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    source_info = {}
    source_info_path = os.path.join(source_dir, "build-info.json")
    if os.path.exists(source_info_path):
        try:
            with open(source_info_path, encoding="utf-8") as f:
                source_info = json.load(f)
        except (OSError, ValueError) as exc:
            print(f"[aviso] build-info.json ilegível na origem: {exc}", file=sys.stderr)

    target_engine["sha256"] = source_hashes
    target_engine["promotedAt"] = promoted_at
    built_from = {
        "engine": source_engine["id"],
        "dir": _norm(args.source),
        "commit": source_info.get("commit"),
        "builtAt": source_info.get("builtAt"),
        "sha256": source_hashes,
    }
    if source_info.get("loveCommit"):
        built_from["loveCommit"] = source_info["loveCommit"]
    if source_info.get("megasourceCommit"):
        built_from["megasourceCommit"] = source_info["megasourceCommit"]
    target_engine["builtFrom"] = built_from
    _save_manifest(manifest)

    build_info = {
        "engine": target_engine["id"],
        "promotedAt": promoted_at,
        "promotedFrom": _norm(args.source),
        "commit": source_info.get("commit"),
        "loveCommit": source_info.get("loveCommit"),
        "megasourceCommit": source_info.get("megasourceCommit"),
        "builtAt": source_info.get("builtAt"),
        "sha256": source_hashes,
    }
    with open(os.path.join(target_dir, "build-info.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(build_info, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print(f"\n[ok] promoção concluída: {args.source} -> {args.target}")
    print(f"     engines/manifest.json atualizado (promotedAt={promoted_at})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

