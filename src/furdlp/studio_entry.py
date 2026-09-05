"""Executable entry point for the optional Windows distribution."""
if __name__ == "__main__":
    import multiprocessing
    import sys
    multiprocessing.freeze_support()
    if "--self-test" in sys.argv:
        import argparse
        from pathlib import Path
        from furdlp.diagnostics import studio_self_test
        parser = argparse.ArgumentParser()
        parser.add_argument("--self-test", type=Path, required=True)
        parser.add_argument("--model", type=Path, required=True)
        args = parser.parse_args()
        raise SystemExit(studio_self_test(args.model, args.self_test))
    from furdlp.gui import launch
    launch()
