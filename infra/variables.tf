variable "region" {
  type    = string
  default = "us-east-2"
}

variable "alert_email" {
  description = "Where alarms are sent"
  type        = string
}

variable "github_repo" {
  description = "The repository allowed to deploy, such as name/repo. Empty means nobody"
  type        = string
  default     = ""
}

variable "github_branch" {
  type    = string
  default = "master"
}

variable "kubernetes_version" {
  type    = string
  default = "1.37"
}

variable "gvisor_release" {
  description = "A fixed release, so every node runs the version that was tested"
  type        = string
  default     = "20261230"
}

variable "gvisor_sha512" {
  description = "Checksum of gvisor.tar.zstd for that release"
  type        = string
  default     = "6f463958aa5e810876abd5e5d0bcf36e4dbfd3b9777e69c2680ce2d8e025ae90568612e07b5b901ad4fe1a72898c43023fc651ec1e050bde0bac2aefccaad9bf"
}
