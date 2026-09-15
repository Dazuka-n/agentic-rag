variable "region" {
  description = "AWS region."
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  description = "Name prefix for every resource."
  type        = string
  default     = "agentic-rag"
}

variable "env" {
  description = "Deployment environment (dev|staging|prod)."
  type        = string
  default     = "dev"
}

variable "image_tag" {
  description = "Image tag in ECR to deploy (CI passes the git sha)."
  type        = string
  default     = "latest"
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "cache_node_type" {
  description = "ElastiCache node type."
  type        = string
  default     = "cache.t4g.micro"
}

variable "api_cpu" {
  description = "Fargate CPU units for api and worker tasks (1024 = 1 vCPU)."
  type        = number
  default     = 1024
}

variable "api_memory" {
  description = "Fargate memory (MiB). bge-m3 + reranker need ~3 GiB resident."
  type        = number
  default     = 4096
}

variable "anthropic_api_key" {
  description = "Anthropic API key. Stored in SSM SecureString, injected into tasks as a secret."
  type        = string
  sensitive   = true
}

variable "llm_model" {
  description = "LLM_MODEL env for the app."
  type        = string
  default     = "claude-sonnet-5-5"
}

variable "rewriter_model" {
  description = "REWRITER_MODEL env for the app."
  type        = string
  default     = "claude-haiku-5-5"
}

variable "judge_model" {
  description = "JUDGE_MODEL env for the app."
  type        = string
  default     = "claude-sonnet-5-5"
}

locals {
  name = "${var.project_name}-${var.env}"
}
