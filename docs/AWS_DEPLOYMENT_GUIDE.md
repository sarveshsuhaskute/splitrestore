# Guide: a small version on real AWS

> **This was not deployed.** The project never created a real AWS resource. Following this guide needs an AWS account with a payment
> method and can cost money. Read the cost section first and check current prices.

## What to deploy

Only the app: two DynamoDB tables, two S3 buckets, one SQS queue, two Lambda functions and one IAM role. That is `infra/public/main.tf`
with small changes. SplitRestore itself stays on the laptop, and its wipe commands must stay blocked.

## Changes needed

| File | Change | Reason |
|---|---|---|
| `infra/public/provider.tf` | Remove `endpoints`, the dummy keys and the `skip_*` lines. Remove the check on `var.endpoint` | They exist to keep the configuration on the emulator |
| `infra/public/main.tf` | Add a random suffix to both bucket names | Bucket names are unique worldwide |
| `infra/public/main.tf` | Set `force_destroy = false` on the backup bucket and turn on versioning | Backups must be hard to delete |
| `infra/public/main.tf` | Add `logs:CreateLogGroup`, `logs:CreateLogStream` and `logs:PutLogEvents` to the role | Lambda needs them for its logs |
| `infra/public/main.tf` | Add a dead-letter queue to the work queue | A message that always fails must not be tried for ever |
| `medroute/aws.py` | Create clients without `endpoint_url` and without keys | Lambda gets temporary credentials from its role |
| `medroute/clients.py` | Replace the PayBank address with a public HTTPS address, or turn the ledger into a stub | The ledger container is not reachable from AWS |
| Backup storage | Use AWS Backup, or a second account, for backups | A mistake in one account must not delete data and backups together |

## Steps

1. Create a budget alert of 1 US dollar in AWS Budgets before anything else.
2. Create an IAM user or role for deployment with access to these five services only. Turn on multi-factor authentication for the root user and never create root keys.
3. `python scripts/build_lambda.py`
4. `tofu init`, then `tofu plan`. Read the plan line by line. Then `tofu apply`.
5. Send one upload, one checkout and one hot reading to `medroute-api` with `aws lambda invoke`. Check that the order is completed and the box is unsafe.
6. Turn on point-in-time recovery for both tables and versioning for the files bucket.
7. For a restore test, restore into **new** table names and compare. Do not delete the original tables.
8. `tofu destroy`, then check the console for leftover buckets, backups and log groups.

## Cost

A test of this size makes a few thousand requests and stores a few megabytes, which is normally very little money. The expensive mistakes are forgotten backups,
a function that calls itself, and logs without an expiry date. Prices and free allowances change, so check the AWS pricing pages on the day.

## How a real restore differs from the emulator

- `RestoreTableFromBackup` creates a new table and usually takes minutes or longer. The emulator needs milliseconds.
- SQS allows one purge every 60 seconds.
- DynamoDB and S3 backups of one AWS Backup plan start in the same window but not at the same instant. That is the exact gap this project studies.
