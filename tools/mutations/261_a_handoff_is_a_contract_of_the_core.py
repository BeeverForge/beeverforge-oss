"""#261: the handoff contract, its check, its command line and its page — every row proven red."""

TEST = "tests/test_the_handoff_contract_and_its_check.py"

C = "beeverforge/contracts/handoff.py"
H = "beeverforge/handoff.py"
CLI = "beeverforge/cli.py"
DOC = "docs/reference/handoff.md"

MUTATIONS = [
    ("the manifest and answers ignore unknown keys instead of refusing them by name",
     C, '_STRICT = ConfigDict(extra="forbid", frozen=True)',
     '_STRICT = ConfigDict(extra="ignore", frozen=True)'),

    ("another contract version is accepted instead of refused by name",
     C, "    if not isinstance(value, str) or value not in SUPPORTED_SCHEMAS:\n",
     "    if False:\n"),

    ("the former contract name is no longer read",
     C, "SUPPORTED_SCHEMAS = (SCHEMA, FORMER_SCHEMA)\n",
     "SUPPORTED_SCHEMAS = (SCHEMA,)\n"),

    ("an anchored YAML document is read instead of refused before parsing",
     H,
     'def read_manifest(text: str) -> HandoffManifest:\n'
     '    """The handoff manifest in `text`; raises `ValueError` in one sentence."""\n'
     "    try:\n"
     "        raw = yaml_io.load(text)\n",
     'def read_manifest(text: str) -> HandoffManifest:\n'
     '    """The handoff manifest in `text`; raises `ValueError` in one sentence."""\n'
     "    try:\n"
     "        raw = yaml_io.load(text, loader=yaml_io.CountingLoader)\n"),

    ("path findings no longer stop the check before a reader opens a file",
     H,
     "    if findings:\n"
     "        return CheckResult(REFUSE, findings)\n"
     "    findings = _path_findings(entries)\n"
     "    if findings:\n"
     "        return CheckResult(REFUSE, findings)\n",
     "    findings = _path_findings(entries)\n"
     "    if findings:\n"
     "        return CheckResult(REFUSE, findings)\n"),

    ("a file the contract does not define under its folder is allowed",
     H,
     "            elif path not in allowed:\n"
     "                out.append(_finding(\n"
     "                    path, f\"is not a file the contract defines under {folder}/; only \"\n"
     "                          f\"`{folder}/{MANIFEST}` and `{folder}/{ANSWERS}` live there\"))\n",
     "            elif False:\n"
     "                out.append(_finding(\n"
     "                    path, f\"is not a file the contract defines under {folder}/; only \"\n"
     "                          f\"`{folder}/{MANIFEST}` and `{folder}/{ANSWERS}` live "
     "there\"))\n"),

    ("a link inside a folder is not refused as a link",
     H,
     "                if stat.S_ISLNK(info.st_mode):\n"
     "                    findings.append(_finding(path, \"is a link; a handoff holds no "
     "links\"))\n"
     "                    continue\n"
     "                if not stat.S_ISREG(info.st_mode):\n",
     "                if False:\n"
     "                    findings.append(_finding(path, \"is a link; a handoff holds no "
     "links\"))\n"
     "                    continue\n"
     "                if not stat.S_ISREG(info.st_mode):\n"),

    ("a zip member named twice is read once instead of refused",
     H, "                if name in seen:\n",
     "                if False:\n"),

    ("the file-count limit of the contract is not enforced",
     H,
     "                count += 1\n"
     "                if count > MAX_FILES:\n"
     "                    findings.append(_finding(\n"
     "                        path, f\"is one file past the limit of {MAX_FILES} files\"))\n",
     "                count += 1\n"
     "                if False:\n"
     "                    findings.append(_finding(\n"
     "                        path, f\"is one file past the limit of {MAX_FILES} files\"))\n"),

    ("the per-file size limit of the contract is not enforced",
     H,
     "                size = max(0, int(info.st_size))\n"
     "                if size > MAX_FILE_BYTES:\n",
     "                size = max(0, int(info.st_size))\n"
     "                if False:\n"),

    ("the total-size limit of the contract is not enforced",
     H,
     "                total += size\n"
     "                if total > MAX_TOTAL_BYTES:\n"
     "                    findings.append(_finding(\n"
     "                        path, f\"brings the handoff to {total} bytes, over the \"\n"
     "                              f\"{MAX_TOTAL_BYTES}-byte limit\"))\n",
     "                total += size\n"
     "                if False:\n"
     "                    findings.append(_finding(\n"
     "                        path, f\"brings the handoff to {total} bytes, over the \"\n"
     "                              f\"{MAX_TOTAL_BYTES}-byte limit\"))\n"),

    ("the path-length limit of the contract is not enforced",
     H, "        if len(path) > MAX_PATH_CHARS:\n",
     "        if False:\n"),

    ("a source that does not exist is refused instead of unreadable",
     H,
     "    except FileNotFoundError:\n"
     "        return CheckResult(UNREADABLE, [_finding(str(source), \"does not exist\")])\n",
     "    except FileNotFoundError:\n"
     "        return CheckResult(REFUSE, [_finding(str(source), \"does not exist\")])\n"),

    ("a failure of the check itself is allowed to escape without a sentence",
     H,
     "    try:\n"
     "        return _check(Path(source))\n"
     "    except HandoffCheckError:\n"
     "        raise\n"
     "    except Exception as exc:  # noqa: BLE001 — a failed check is never read as a refusal\n"
     "        said = _one_line(str(exc)) or type(exc).__name__\n"
     "        raise HandoffCheckError(f\"the handoff check failed: {said[:300]}\") from exc\n",
     "    return _check(Path(source))\n"),

    ("the command maps the unreadable verdict to exit 0",
     CLI, '    code = {"take": 0, "refuse": 1, "unreadable": 2}.get(result.verdict)\n',
     '    code = {"take": 0, "refuse": 1, "unreadable": 0}.get(result.verdict)\n'),

    ("the command used wrongly exits 2 instead of 3",
     CLI,
     "                exc.show()\n"
     "                raise typer.Exit(3) from None\n",
     "                exc.show()\n"
     "                raise typer.Exit(2) from None\n"),

    ("a failed check exits 2 instead of 4",
     CLI,
     "        typer.echo(f\"the handoff check failed: {said[:300]}\")\n"
     "        raise typer.Exit(4) from None\n",
     "        typer.echo(f\"the handoff check failed: {said[:300]}\")\n"
     "        raise typer.Exit(2) from None\n"),

    ("the manifest example on the page drifts away from the contract",
     DOC,
     "schema: beeverforge.handoff/1\n"
     "producer: Prototype Builder\n",
     "schema: beeverforge.handoff/2\n"
     "producer: Prototype Builder\n"),

    ("the limits table on the page states a number the code does not read",
     DOC, "| `MAX_FILES` | `2000` | files in one handoff |\n",
     "| `MAX_FILES` | `2001` | files in one handoff |\n"),

    ("a corrupt archive that names a member in broken UTF-8 fails the check instead of "
     "being unreadable",
     H,
     "    except _Unreadable:\n"
     "        raise\n"
     "    except (OSError, EOFError, zipfile.BadZipFile, RuntimeError, NotImplementedError, "
     "ValueError,\n"
     "            zlib.error) as exc:\n",
     "    except _Unreadable:\n"
     "        raise\n"
     "    except (OSError, EOFError, zipfile.BadZipFile, RuntimeError, NotImplementedError,\n"
     "            zlib.error) as exc:\n"),

    ("an empty hidden folder in a handoff folder is not refused",
     H,
     "                kept.append(folder)\n"
     "                entries.append(_Entry(path, full, 0, is_directory=True))\n",
     "                kept.append(folder)\n"),

    ("an empty hidden folder in a zip is not refused",
     H,
     "                    else:\n"
     "                        entries.append(_Entry(name, info, 0, is_directory=True))\n",
     "                    else:\n"
     "                        pass\n"),

    ("a folder under the contract's folder is named as a file instead of a folder",
     H,
     "        if entry.is_directory:\n",
     "        if False:\n"),

    ("the file-count limit of the contract is not enforced on a zip",
     H,
     "                count += 1\n"
     "                if count > MAX_FILES:\n"
     "                    findings.append(_finding(\n"
     "                        _shown(raw), f\"is one file past the limit of {MAX_FILES} "
     "files\"))\n",
     "                count += 1\n"
     "                if False:\n"
     "                    findings.append(_finding(\n"
     "                        _shown(raw), f\"is one file past the limit of {MAX_FILES} "
     "files\"))\n"),

    ("the per-file size limit of the contract is not enforced on a zip",
     H,
     "                size = max(0, int(info.file_size))\n"
     "                if size > MAX_FILE_BYTES:\n",
     "                size = max(0, int(info.file_size))\n"
     "                if False:\n"),

    ("the total-size limit of the contract is not enforced on a zip",
     H,
     "                total += size\n"
     "                if total > MAX_TOTAL_BYTES:\n"
     "                    findings.append(_finding(\n"
     "                        name, f\"brings the handoff to {total} bytes, over the \"\n"
     "                              f\"{MAX_TOTAL_BYTES}-byte limit\"))\n",
     "                total += size\n"
     "                if False:\n"
     "                    findings.append(_finding(\n"
     "                        name, f\"brings the handoff to {total} bytes, over the \"\n"
     "                              f\"{MAX_TOTAL_BYTES}-byte limit\"))\n"),

    ("the command says a failed check twice when the check itself makes the sentence",
     CLI,
     "    except handoff.HandoffCheckError as exc:\n"
     "        said = \" \".join(str(exc).split()) or type(exc).__name__\n"
     "        typer.echo(said[:300])\n",
     "    except handoff.HandoffCheckError as exc:\n"
     "        said = \" \".join(str(exc).split()) or type(exc).__name__\n"
     "        typer.echo(f\"the handoff check failed: {said[:300]}\")\n"),

    ("an absolute root directory entry in a zip is ignored instead of refused",
     H,
     "                    text = raw.replace(\"\\\\\", \"/\")\n"
     "                    if not text.startswith(\"/\") and all(part in (\"\", \".\")\n"
     "                                                       for part in text.split(\"/\")):\n",
     "                    text = raw.replace(\"\\\\\", \"/\")\n"
     "                    if all(part in (\"\", \".\") for part in text.split(\"/\")):\n"),
]
