## Summary
- What does this PR change and why?

## Verification Checklist
- [ ] `python scripts/sync_version.py --check` passed
- [ ] `python scripts/run_full_check.py --offline` passed
- [ ] `python -m unittest bots.pandemonium_bot.tests.test_pandemonium_bot -v` passed (if Bot touched)
- [ ] `npm run build` in `frontend/` succeeded with zero warnings/errors (if UI touched)
- [ ] No hardcoded private LAN IPs, usernames, credentials, or third-party copyrighted assets committed
