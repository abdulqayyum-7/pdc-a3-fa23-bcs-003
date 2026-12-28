# PDC Assignment 3 — FA23-BCS-003

Personalized, durable plagiarism checker for the Deadline Night assignment.

## Components

- `checker.py`: personalized 3-word fingerprints, pair scoring, and mergeable summaries.
- `coordinator.py`: JSON API, 20-second task leases, first-answer-wins commits, and SQLite persistence.
- `helper.py`: long-running worker loop that builds deterministic reports and completes assigned comparison ranges.
- `corpus.py` and `dashboard.html`: supplied assignment files, unchanged.
- `k8s.yaml`: namespace, PVC, coordinator and helper Deployments, and LoadBalancer Service.
- `selfcheck.py`: supplied grader script, kept out of the published application image/repository.

## Local development

Python 3.8+ is sufficient. In separate terminals:

```bash
python coordinator.py
```

```bash
POD_NAME=helper-local NODE_NAME=local COORDINATOR_URL=http://127.0.0.1:8000 python helper.py
```

On PowerShell, set those values with `$env:POD_NAME`, `$env:NODE_NAME`, and `$env:COORDINATOR_URL` before running `python helper.py`.

Open <http://127.0.0.1:8000>, submit a job, and inspect `GET /jobs/<job_id>` for its result. The local coordinator database defaults to `/data/checker.sqlite3`; set `DB_PATH` to a writable local path for laptop runs.

## Build and deploy

```bash
docker build -t abdulqayyum7/pdc-a3-fa23-bcs-003:v1 .
docker push abdulqayyum7/pdc-a3-fa23-bcs-003:v1
```

Set the image tag in `k8s.yaml` to the pushed tag, then apply it on the k3s master:

```bash
sudo k3s kubectl apply -f k8s.yaml
sudo k3s kubectl get nodes,pods,svc,pvc -n pdc -o wide
```

The assignment's `make_access.sh` is intended to run on the master once the checker is deployed. Keep its generated `access.txt` private and out of version control.

For the current AWS Free-plan deployment, the image is built locally on both k3s nodes with the Docker Hub assignment tag and imported into each node's containerd. The Kubernetes manifests use imagePullPolicy: Never for that local deployment. Publishing a public Docker Hub image requires the student's Docker Hub login.
