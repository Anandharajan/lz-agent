# Fictional translated network (Terraform)
resource "aws_vpc" "legacy_batch" {
  cidr_block = "10.42.8.0/24"
}
resource "aws_subnet" "legacy_batch_a" {
  vpc_id     = aws_vpc.legacy_batch.id
  cidr_block = "10.42.8.0/26"
}
