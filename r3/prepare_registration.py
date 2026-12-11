"""Prepare a public-key registration REQUEST only. Never generates keys, signs, deploys or consumes approval."""
import argparse,hashlib,json,re,os
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from verify_contract import ROOT, CONTRACT, verify, require, sha, digest
# Public RFC 8032 vectors used in this project and other standard examples, not independent signers.
TEST_KEYS={bytes.fromhex(x) for x in ['d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a','3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c','fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025']}
def prepare(pub_path,fingerprint,expected_contract,reviewer_reference,output,root=ROOT):
    root=Path(root);c=verify(root);h=sha(root/CONTRACT)
    require(re.fullmatch('[0-9a-f]{64}',expected_contract) is not None and expected_contract==h,'INDEPENDENT_CONTRACT_DIGEST_MISMATCH')
    require(re.fullmatch('[0-9a-f]{64}',fingerprint) is not None,'INVALID_FINGERPRINT')
    require(isinstance(reviewer_reference,str) and 1<=len(reviewer_reference.strip())<=200,'REVIEWER_REFERENCE_REQUIRED')
    data=Path(pub_path).read_bytes();require(len(data)<=16384 and b'PRIVATE KEY' not in data and data.count(b'-----BEGIN PUBLIC KEY-----')==1 and data.count(b'-----END PUBLIC KEY-----')==1,'PUBLIC_KEY_ONLY')
    key=serialization.load_pem_public_key(data);require(isinstance(key,Ed25519PublicKey),'ED25519_REQUIRED')
    raw=key.public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw);require(raw not in TEST_KEYS and raw!=bytes(32),'KNOWN_TEST_KEY_FORBIDDEN')
    actual=hashlib.sha256(key.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest();require(actual==fingerprint,'FINGERPRINT_MISMATCH')
    result={'schema':'ofc.r3.public_key_registration_request.v1','status':'PENDING_INDEPENDENT_REVIEW_NOT_REGISTERED','review_contract_sha256':h,'public_key_spki_sha256':actual,'public_key_pem':key.public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).decode(),'reviewer_reference_user_supplied':reviewer_reference.strip(),'independence_verified':False,'ownership_verified':False,'operational_key_registered':False,'approval_token_issued':False,'signable_for_inference':False,'deployment_authorized':False,'promotion_status':'BLOCKED','proposed_future_execution_branch':c['target']['proposed_future_execution_branch']}
    result['request_sha256']=digest(result)
    # Exclusive creation. Do not overwrite existing data.
    with Path(output).open('x',encoding='utf-8') as f:json.dump(result,f,indent=2,sort_keys=True);f.write('\n')
    return result
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--public-key',required=True);p.add_argument('--independently-confirmed-fingerprint',required=True);p.add_argument('--expected-review-contract-sha256',required=True);p.add_argument('--reviewer-reference',required=True);p.add_argument('--output',required=True);a=p.parse_args();r=prepare(a.public_key,a.independently_confirmed_fingerprint,a.expected_review_contract_sha256,a.reviewer_reference,a.output);print(json.dumps({k:v for k,v in r.items() if k!='public_key_pem'},indent=2))
