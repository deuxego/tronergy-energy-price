# Contributing

Bug reports, examples and fixes are welcome.

- Wrong or missing price: open an issue with the time in UTC and the response you got.
- SDK bug: include the language version, the SDK version and the error code. Remove your API key first. Bugs in the official packages belong in [Tronergy/tronergy-packages](https://github.com/Tronergy/tronergy-packages/issues). The `sdk` folder here is the older one-file SDK, which gets fixes but no new features.
- New example: keep it small and runnable. Never put a private key in code.

## Before you open a pull request

Run the tests from the root of the repository. They need no API key and never send an order.

```sh
python3 sdk/tests/test_client.py
node --test sdk/tests/test_client.mjs
python3 tools/tests/test_fee_study.py
```

Scripts write the figures on most pages again several times a day, so please report a wrong figure as an issue instead of editing it by hand.

Code you send is published under the MIT licence.
