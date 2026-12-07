Put Apple's root CA certificates here as DER files with a `.cer` extension,
for example `AppleRootCA-G3.cer`. They are needed when `APPSTORE_ENV` is
`sandbox` or `production`. See the main README, section "Apple root
certificates". Without them the server starts but refuses every purchase
verification and App Store notification (it fails closed).
