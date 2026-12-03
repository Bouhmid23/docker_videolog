import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/egress/status", "/minio/status", "/stats", "/alerts"])
async def test_supervision_routes_refuse_regular_accounts(client, mock_claims, path):
    mock_claims.update({"uid": "ath-1", "email": "a@club.fr", "email_verified": True, "platform_admin": False})
    r = await client.get(path)
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_supervision_routes_open_to_platform_admin(client, mock_claims):
    mock_claims.update({"platform_admin": True})
    assert (await client.get("/stats")).status_code == 200
    assert (await client.get("/alerts")).status_code == 200


@pytest.mark.asyncio
async def test_health_stays_public(client):
    assert (await client.get("/health")).status_code == 200


@pytest.mark.asyncio
async def test_onboarding_requires_explicit_age_and_terms(client, mock_claims):
    mock_claims.update({"uid": "new-1", "email": "new@club.fr", "email_verified": True})
    base = {"account_type": "club", "organization_name": "Club Test", "first_name": "A", "last_name": "B"}
    # champs absents : refusé (plus de valeur par défaut)
    assert (await client.post("/v1/me/onboarding", json=base)).status_code == 422
    assert (await client.post("/v1/me/onboarding", json={**base, "age_confirmed": True})).status_code == 422
    assert (await client.post("/v1/me/onboarding", json={**base, "age_confirmed": True, "terms_accepted": False})).status_code == 422
    ok = await client.post("/v1/me/onboarding", json={**base, "age_confirmed": True, "terms_accepted": True})
    assert ok.status_code in (200, 201)


async def _invite(client, mock_claims, email):
    mock_claims.update({"uid": "own-1", "email": "owner@club.fr", "email_verified": True})
    await client.post(
        "/v1/me/onboarding",
        json={"account_type": "club", "organization_name": "Club Test", "first_name": "O", "last_name": "W",
              "age_confirmed": True, "terms_accepted": True},
    )
    org_id = (await client.get("/v1/me")).json()["memberships"][0]["org_id"]
    r = await client.post(f"/v1/orgs/{org_id}/invitations", json={"email": email, "role": "athlete", "group_ids": []})
    return r.json()["invite_url"].split("/invite/")[-1]


@pytest.mark.asyncio
async def test_new_person_must_consent_to_accept_an_invitation(client, mock_claims):
    token = await _invite(client, mock_claims, "nouveau@test.fr")
    mock_claims.update({"uid": "new-9", "email": "nouveau@test.fr", "email_verified": False})
    assert (await client.post(f"/v1/invitations/{token}/accept", json={})).status_code == 422
    ok = await client.post(f"/v1/invitations/{token}/accept", json={"age_confirmed": True, "terms_accepted": True})
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_existing_account_is_not_asked_again(client, mock_claims):
    import db as db_mod
    await db_mod.users_col.insert_one({"_id": "old-1", "email": "ancien@test.fr", "email_verified": True})
    token = await _invite(client, mock_claims, "ancien@test.fr")
    mock_claims.update({"uid": "old-1", "email": "ancien@test.fr", "email_verified": True})
    ok = await client.post(f"/v1/invitations/{token}/accept", json={})
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_accept_my_invitation_records_consent_when_given(client, mock_claims):
    import db as db_mod
    await _invite(client, mock_claims, "web@test.fr")
    mock_claims.update({"uid": "web-1", "email": "web@test.fr", "email_verified": True})
    pending = (await client.get("/v1/me/invitations")).json()["invitations"]
    assert len(pending) == 1
    ok = await client.post(
        f"/v1/me/invitations/{pending[0]['id']}/accept",
        json={"age_confirmed": True, "terms_accepted": True},
    )
    assert ok.status_code == 200
    user = await db_mod.users_col.find_one({"_id": "web-1"})
    assert user["terms_accepted_at"] and user["age_confirmed_at"]


@pytest.mark.asyncio
async def test_accept_my_invitation_without_body_still_works_for_mobile(client, mock_claims):
    await _invite(client, mock_claims, "mob@test.fr")
    mock_claims.update({"uid": "mob-1", "email": "mob@test.fr", "email_verified": True})
    pending = (await client.get("/v1/me/invitations")).json()["invitations"]
    assert (await client.post(f"/v1/me/invitations/{pending[0]['id']}/accept")).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("visible,expected", [(None, False), (True, True)])
async def test_new_organization_is_private_unless_the_coach_chooses_otherwise(client, mock_claims, visible, expected):
    mock_claims.update({"uid": f"own-{expected}", "email": f"o{expected}@club.fr", "email_verified": True})
    payload = {"account_type": "solo_coach", "organization_name": "Coaching Test", "first_name": "A", "last_name": "B",
              "age_confirmed": True, "terms_accepted": True}
    if visible is not None:
        payload["visible_in_directory"] = visible
    r = await client.post("/v1/me/onboarding", json=payload)
    assert r.status_code == 201
    org = r.json()["organization"]
    assert org["is_public"] is expected
    assert org["accepting_join_requests"] is expected
