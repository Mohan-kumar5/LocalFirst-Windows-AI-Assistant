# Signed access token binding (Stage 115)
Official OpenAI token reference reviewed 2026-12-28:
https://developers.openai.com/siwc/token-sharing-open-source/token-reference .
The documented access JWT has an issuer, resource audience, selected client and
subject, scope and time claims, token identifier, and opaque authentication
metadata. Hover verifies both authorization grant signatures using one trusted
issuer keyset before a protected record can be activated. It compares the
signed scope set against the grant, and clamps the stored expiry. Metadata
is only structurally checked, never decrypted or used to infer plan eligibility.
Renewal uses the same verification. Before catalog/inference candidate dispatch,
the actual protected token is reverified against fresh fixed issuer metadata,
including legacy records; unverifiable or inconsistent expiry fails closed.
No provider inference is made merely to verify a signature. A stale revision
or cancelled selection remains invalid under the existing lease checks.
No actual account, entitlement, plan cost, sign-in or native integration was
tested. Public live sign-in/dispatch routes remain disabled. The transport and
JWT tests use dummy signed tokens; reviewed dependency version checks are mocked
in cloud fixtures only. Real provider key rotation and actual claims remain
subject to separate authorized integration testing. No automatic account switch,
usage reset, retry or subscription inference is added.
