# House Carl reader (GPL-3.0-only)

This folder holds the toolkit's small House Carl reader: `Program.cs` and `Reopen.csproj` (its source) and
`HouseCarlReopen.dll` (that source, built). Before House Carl publishes a plugin, the toolkit asks this reader to open
the final file with House Carl's own reader, and publishes nothing if it cannot (GitHub issue #28).

- **License:** the reader is compiled against, and calls, House Carl's `housecarl-core` and the Mutagen libraries,
  which are GPL-3.0-only. So this folder, source and DLL, is licensed under the **GNU General Public License, version
  3 only**; the license text is `COPYING` here. The rest of the toolkit stays MIT (see the repository's `LICENSE`).
- **Not included:** House Carl and Mutagen themselves. They are downloaded from their own release when House Carl is
  installed, are referenced at run time and are never copied into the toolkit.
- **Corresponding source:** `Program.cs` and `Reopen.csproj` here, built by `scripts/build_housecarl_reopen.py` in the
  toolkit's GitHub repository with the .NET SDK it pins. The build is reproducible: it gives exactly the shipped DLL,
  whose SHA-256 is `READER_SHA256` in `tools/housecarl_integration/runtime.py`; the toolkit refuses to run any other.
