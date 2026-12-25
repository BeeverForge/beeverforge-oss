"""Installs this repository into the virtual environment that runs this file: a `.pth` line naming
the checkout. Standard library only, so nothing is downloaded."""

import pathlib
import sysconfig

here = pathlib.Path(__file__).resolve().parent
(pathlib.Path(sysconfig.get_paths()["purelib"]) / "this-product.pth").write_text(f"{here}\n")
