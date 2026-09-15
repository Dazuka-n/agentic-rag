output "alb_dns_name" {
  description = "Public HTTP endpoint of the API."
  value       = aws_lb.api.dns_name
}

output "ecr_repository_url" {
  description = "Push images here; CI tags with the git sha."
  value       = aws_ecr_repository.app.repository_url
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "ecs_service_names" {
  value = {
    api    = aws_ecs_service.api.name
    worker = aws_ecs_service.worker.name
    qdrant = aws_ecs_service.qdrant.name
  }
}
