# infra/terraform

Small, single-region AWS deployment of agentic-rag on ECS Fargate. This exists to show the service is deployable, not to run at scale.

```
Internet -> ALB (:80) -> ECS api task (:8000)
                         ECS worker task  --arq-->  ElastiCache Redis
                         ECS qdrant task  (EFS-backed, Cloud Map DNS: qdrant.<name>)
                         RDS Postgres 16 (private)
Secrets: SSM Parameter Store SecureString -> task definition `secrets`
```

## Cost estimate (ap-south-1, on-demand, 730 h/month)

| Resource | Size | ~USD/month |
|---|---|---|
| NAT Gateway (single) | hourly + data | 33 |
| Fargate api | 1 vCPU / 4 GiB | 36 |
| Fargate worker | 1 vCPU / 4 GiB | 36 |
| Fargate qdrant | 0.5 vCPU / 2 GiB | 18 |
| ALB | 1 LCU-ish | 18 |
| RDS Postgres | db.t4g.micro, 20 GB gp3 | 14 |
| ElastiCache Redis | cache.t4g.micro | 12 |
| EFS, CloudWatch, ECR, SSM | small | 3 |
| **Total** | | **~170** |

Dev-tier (scale `api`/`worker` desired_count to 0 when idle, keep data stores): **~$60-80/mo**.
The NAT gateway is the fixed tax; drop it entirely by giving tasks public IPs if you accept that trade-off.

## Apply

```bash
cd infra/terraform
cp backend.tf.example backend.tf   # optional: remote state
terraform init
terraform apply -var="anthropic_api_key=$ANTHROPIC_API_KEY"

# first deploy: push an image, then point the services at it
aws ecr get-login-password | docker login --username AWS --password-stdin "$(terraform output -raw ecr_repository_url)"
docker build -f infra/docker/Dockerfile -t "$(terraform output -raw ecr_repository_url):latest" ../..
docker push "$(terraform output -raw ecr_repository_url):latest"
aws ecs update-service --cluster "$(terraform output -raw ecs_cluster_name)" --service api --force-new-deployment

# run migrations once (one-off task with the api image)
aws ecs run-task --cluster "$(terraform output -raw ecs_cluster_name)" --launch-type FARGATE \
  --task-definition agentic-rag-dev-api \
  --network-configuration "awsvpcConfiguration={subnets=[<private-subnet-id>],securityGroups=[<ecs-sg-id>]}" \
  --overrides '{"containerOverrides":[{"name":"api","command":["alembic","upgrade","head"]}]}'

curl "http://$(terraform output -raw alb_dns_name)/health"
```

CI (`.github/workflows/ci.yml`) pushes `:${GITHUB_SHA}` and `:latest` to ECR and force-redeploys the services; it needs an IAM role for GitHub OIDC with ECR push + `ecs:UpdateService`/`ecs:DescribeServices` on this cluster, passed as the `AWS_ROLE_TO_ASSUME` secret.

## Destroy

```bash
terraform destroy -var="anthropic_api_key=x"
```

`skip_final_snapshot = true` and `force_delete = true` on ECR are set on purpose so destroy is clean. Pause instead of destroy: `aws ecs update-service --desired-count 0` on `api`, `worker`, `qdrant`.

## Not included (deliberately)

- HTTPS: needs a domain and ACM cert. Add a 443 listener and redirect 80.
- Autoscaling: one task each is enough for a demo.
- Multi-AZ RDS / Redis replication.
- WAF, VPC endpoints (they would remove the NAT gateway cost, at the price of 5 more interface endpoints).
