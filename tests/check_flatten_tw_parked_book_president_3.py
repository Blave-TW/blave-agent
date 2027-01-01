"""Share 3 of 3 of 統一's run of tests/_flatten_tw_parked_book.py: one broker a file, cut so that none comes near the gate's 600 seconds."""
import os
import runpy

runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_flatten_tw_parked_book.py"), init_globals={"ONLY": "president", "SHARE": 3})
