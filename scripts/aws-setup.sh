#!/bin/bash
# Puts the checker on AWS. Run it from the project folder in Git Bash, after "terraform apply" in infra/.
# It is safe to run again.
set -euo pipefail

out() { terraform -chdir=infra output -raw "$1"; }
image() { terraform -chdir=infra output -json images | python -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
# create something, or update it if it is already there
put() { kubectl create "$@" --dry-run=client -o yaml | kubectl apply -f -; }

for file in secrets/webhook.txt secrets/app.pem proxy/conf/mitmproxy-ca.pem proxy/conf/mitmproxy-ca-cert.pem; do
  [ -f "$file" ] || { echo "Missing $file. See the README."; exit 1; }
done
: "${GITHUB_APP_ID:?Set GITHUB_APP_ID first}"
[ -z "$(git status --porcelain)" ] || { echo "Commit your changes first, because images are named after the commit."; exit 1; }

REGION=$(out region)
TAG=$(git rev-parse HEAD)
API="$(image api):$TAG"
WORKER="$(image worker):$TAG"

# a separate settings file, so kubectl on this computer keeps using kind by default
export KUBECONFIG="$PWD/infra/.kubeconfig"
aws eks update-kubeconfig --region "$REGION" --name "$(out cluster_name)" --kubeconfig "$KUBECONFIG"

echo "--- images"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${API%%/*}"
for name in api worker; do
  url="$(image $name):$TAG"
  docker manifest inspect "$url" > /dev/null 2>&1 && continue     # already there
  docker build --platform linux/amd64 --provenance=false --target "$name" -t "$url" .
  docker push "$url"
done

echo "--- namespaces"
kubectl kustomize k8s-aws | python -c "
import sys, yaml
print(yaml.dump_all(d for d in yaml.safe_load_all(sys.stdin) if d['kind'] == 'Namespace'))" | kubectl apply -f -

echo "--- settings and secrets"
put configmap proxy-addon -n proxy --from-file=proxy/allowlist.py --from-file=proxy/decoys.py
put configmap proxy-cert -n sandbox --from-file=proxy/conf/mitmproxy-ca-cert.pem
put configmap tracer-script -n monitor --from-file=tracer/read_trace.py
put secret generic proxy-ca -n proxy --from-file=proxy/conf/mitmproxy-ca.pem
kubectl get secret decoy-key -n proxy > /dev/null 2>&1 ||
  kubectl create secret generic decoy-key -n proxy --from-literal=key="$(python -c 'import secrets; print(secrets.token_hex(32))')"
put secret generic github -n checker --from-file=app.pem=secrets/app.pem \
  --from-literal=app-id="$GITHUB_APP_ID" --from-literal=webhook-secret="$(tr -d '\r\n' < secrets/webhook.txt)"
put configmap settings -n checker --from-literal=QUEUE_URL="$(out queue_url)" \
  --from-literal=AWS_DEFAULT_REGION="$REGION" --from-literal=METRICS_NAMESPACE=ai-code-checker
DATABASE_URL=$(aws secretsmanager get-secret-value --region "$REGION" --secret-id "$(out database_secret)" \
  --query SecretString --output text | HOST="$(out database_host)" python -c "
import json, os, sys, urllib.parse
s = json.load(sys.stdin)
print(f\"postgresql://{s['username']}:{urllib.parse.quote(s['password'], safe='')}@{os.environ['HOST']}/checker?sslmode=require\")")
put secret generic database -n checker --from-literal=DATABASE_URL="$DATABASE_URL"

echo "--- deploy"
kubectl kustomize k8s-aws | sed "s#image: api\$#image: $API#; s#image: worker\$#image: $WORKER#" | kubectl apply -f -
kubectl rollout status deployment/proxy -n proxy --timeout=300s
kubectl rollout status daemonset/tracer -n monitor --timeout=300s
kubectl rollout status deployment/api -n checker --timeout=300s
kubectl rollout status deployment/worker -n checker --timeout=900s

echo
echo "Now test the sandbox before you check any pull request:"
echo "  KUBECONFIG=infra/.kubeconfig python -m pytest tests/test_isolation.py tests/test_proxy.py -v"
echo "Then put this address in the GitHub App's webhook settings:"
echo "  $(out webhook_url)"
