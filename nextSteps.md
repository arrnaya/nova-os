Recommended next step
On the Ubuntu NOVA machine, run:

cd /path/to/nova-os
cd nova-core && python -m pytest tests/test_routers.py -v
make test
Then start the services and confirm the endpoints work:

curl http://localhost:8765/health
curl http://localhost:8765/audit
curl http://localhost:8765/upgrade/status
If you want to continue with Option B (calendar/comms/sandbox stubs + tests for nova-exec/screen/shell/voice), let me know and I'll proceed.
