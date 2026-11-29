terraform {
  required_version = ">= 1.5"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "8.12.0"
    }
  }
}

variable "project_id" {
  description = "Free Trial project that will own the GKE resources."
  type        = string
  default     = "project-906be6f7-8479-464b-a26"
}

locals {
  name   = "s2z-gke"
  region = "us-central1"
  zone   = "us-central1-a"
}

provider "google" {
  project = var.project_id
  region  = local.region
  zone    = local.zone
}

resource "google_compute_network" "gke" {
  name                    = local.name
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "gke" {
  name          = local.name
  region        = local.region
  network       = google_compute_network.gke.id
  ip_cidr_range = "10.24.0.0/24"

  secondary_ip_range {
    range_name    = "pods"
    ip_cidr_range = "10.25.0.0/20"
  }

  secondary_ip_range {
    range_name    = "services"
    ip_cidr_range = "10.26.0.0/24"
  }
}

resource "google_service_account" "nodes" {
  account_id   = "s2z-gke-nodes"
  display_name = "Scale to zero GKE nodes"
}

resource "google_project_iam_member" "nodes" {
  project = var.project_id
  role    = "roles/container.defaultNodeServiceAccount"
  member  = "serviceAccount:${google_service_account.nodes.email}"
}

resource "google_artifact_registry_repository" "images" {
  location      = local.region
  repository_id = local.name
  description   = "Temporary Docker images for the GKE CPU trial"
  format        = "DOCKER"
}

resource "google_artifact_registry_repository_iam_member" "pull" {
  location   = google_artifact_registry_repository.images.location
  repository = google_artifact_registry_repository.images.repository_id
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.nodes.email}"
}

resource "google_container_cluster" "gke" {
  name                = local.name
  location            = local.zone
  network             = google_compute_network.gke.id
  subnetwork          = google_compute_subnetwork.gke.id
  deletion_protection = false
  networking_mode     = "VPC_NATIVE"
  logging_service     = "none"
  monitoring_service  = "none"

  # The zonal default pool exists only during creation on older GKE versions.
  remove_default_node_pool = true
  initial_node_count       = 1

  node_config {
    machine_type    = "e2-standard-2"
    disk_type       = "pd-standard"
    disk_size_gb    = 30
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
  }

  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }

  release_channel {
    channel = "REGULAR"
  }

  # Remove idle worker nodes sooner than the default BALANCED profile.
  cluster_autoscaling {
    autoscaling_profile = "OPTIMIZE_UTILIZATION"
  }

  addons_config {
    http_load_balancing {
      disabled = true
    }

    gce_persistent_disk_csi_driver_config {
      enabled = true
    }
  }

  depends_on = [google_project_iam_member.nodes]
}

resource "google_container_node_pool" "system" {
  name       = "system"
  cluster    = google_container_cluster.gke.id
  location   = local.zone
  node_count = 1

  node_config {
    machine_type    = "e2-standard-2"
    image_type      = "COS_CONTAINERD"
    disk_type       = "pd-standard"
    disk_size_gb    = 30
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]

    labels = {
      pool = "system"
    }
  }

  depends_on = [google_artifact_registry_repository_iam_member.pull]
}

resource "google_container_node_pool" "workers" {
  name                      = "workers"
  cluster                   = google_container_cluster.gke.id
  location                  = local.zone
  initial_node_count        = 0
  ignore_node_count_changes = true

  autoscaling {
    min_node_count = 0
    max_node_count = 2
  }

  node_config {
    machine_type    = "e2-standard-4"
    image_type      = "COS_CONTAINERD"
    disk_type       = "pd-standard"
    disk_size_gb    = 30
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]

    labels = {
      pool = "workers"
    }

    taint {
      key    = "workload"
      value  = "llm"
      effect = "NO_SCHEDULE"
    }
  }

  depends_on = [
    google_artifact_registry_repository_iam_member.pull,
    google_container_node_pool.system,
  ]
}
