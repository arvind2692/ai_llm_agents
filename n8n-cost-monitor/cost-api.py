# AWS Cost Monitoring API
# Flask REST API that analyzes AWS costs and finds optimization opportunities

from flask import Flask, jsonify, request
import boto3
from datetime import datetime, timedelta
import os
import logging

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Load AWS credentials from environment variables
REGION = os.environ.get('AWS_DEFAULT_REGION', 'us-west-2')
ACCESS_KEY = os.environ.get('AWS_ACCESS_KEY_ID')
SECRET_KEY = os.environ.get('AWS_SECRET_ACCESS_KEY')


# Create AWS service client with credentials
def get_client(service, region=None):
    return boto3.client(
        service,
        region_name=region or REGION,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY
    )


# Get AWS cost breakdown for specified number of days
def get_cost_data(days=7):
    # Cost Explorer must use us-east-1 region (global service)
    client = get_client('ce', region='us-east-1')
    end = datetime.now().strftime('%Y-%m-%d')
    start = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')

    # Query Cost Explorer API for daily costs grouped by service
    response = client.get_cost_and_usage(
        TimePeriod={'Start': start, 'End': end},
        Granularity='DAILY',
        Metrics=['UnblendedCost'],
        GroupBy=[{'Type': 'DIMENSION', 'Key': 'SERVICE'}]
    )

    # Aggregate costs by service
    total_cost = 0
    service_costs = {}
    for result in response['ResultsByTime']:
        for group in result['Groups']:
            service = group['Keys'][0]
            amount = float(group['Metrics']['UnblendedCost']['Amount'])
            total_cost += amount
            if service not in service_costs:
                service_costs[service] = 0
            service_costs[service] += amount

    # Sort services by cost (highest first)
    sorted_services = sorted(service_costs.items(), key=lambda x: x[1], reverse=True)

    return {
        'period': {'start': start, 'end': end, 'days': days},
        'total_cost': round(total_cost, 2),
        'currency': 'USD',
        'top_services': [
            {'service': s, 'cost': round(c, 2)}
            for s, c in sorted_services if c > 0.001
        ]
    }


# Find EC2 instances with low CPU usage (potential waste)
def get_underutilized_instances():
    ec2 = get_client('ec2')
    cw = get_client('cloudwatch')

    # Get all running EC2 instances
    instances = ec2.describe_instances(
        Filters=[{'Name': 'instance-state-name', 'Values': ['running']}]
    )

    underutilized = []
    total_running = 0

    for reservation in instances['Reservations']:
        for instance in reservation['Instances']:
            total_running += 1
            instance_id = instance['InstanceId']
            instance_type = instance['InstanceType']

            try:
                # Get average CPU usage for last 7 days
                cpu = cw.get_metric_statistics(
                    Namespace='AWS/EC2',
                    MetricName='CPUUtilization',
                    Dimensions=[{'Name': 'InstanceId', 'Value': instance_id}],
                    StartTime=datetime.utcnow() - timedelta(days=7),
                    EndTime=datetime.utcnow(),
                    Period=86400,  # Daily aggregation
                    Statistics=['Average']
                )

                if cpu['Datapoints']:
                    avg_cpu = sum(d['Average'] for d in cpu['Datapoints']) / len(cpu['Datapoints'])
                    # Flag instances with less than 10% CPU usage
                    if avg_cpu < 10:
                        underutilized.append({
                            'instance_id': instance_id,
                            'type': instance_type,
                            'avg_cpu': round(avg_cpu, 2)
                        })
            except Exception:
                pass

    return {
        'total_running': total_running,
        'underutilized_count': len(underutilized),
        'underutilized_instances': underutilized
    }


# Find EBS volumes not attached to any EC2 instance
def get_unused_volumes():
    ec2 = get_client('ec2')

    # Query for volumes with 'available' status (not attached)
    volumes = ec2.describe_volumes(
        Filters=[{'Name': 'status', 'Values': ['available']}]
    )

    unused = []
    total_size_gb = 0

    for vol in volumes['Volumes']:
        size = vol['Size']
        total_size_gb += size
        unused.append({
            'volume_id': vol['VolumeId'],
            'size_gb': size,
            'type': vol['VolumeType']
        })

    return {
        'unused_count': len(unused),
        'total_wasted_gb': total_size_gb,
        'unused_volumes': unused
    }


# Find S3 objects older than 30 days (potential cleanup candidates)
def get_old_s3_objects():
    s3 = get_client('s3')
    cutoff = datetime.now(tz=None) - timedelta(days=30)

    try:
        buckets = s3.list_buckets()
    except Exception as e:
        return {'error': str(e), 'total_old_objects': 0, 'buckets': []}

    bucket_stats = []
    total_old = 0

    # Check each bucket for old objects
    for bucket in buckets.get('Buckets', []):
        bucket_name = bucket['Name']
        old_count = 0
        try:
            # Paginate through all objects in bucket
            paginator = s3.get_paginator('list_objects_v2')
            for page in paginator.paginate(Bucket=bucket_name):
                for obj in page.get('Contents', []):
                    last_modified = obj['LastModified'].replace(tzinfo=None)
                    # Count objects not modified in 30+ days
                    if last_modified < cutoff:
                        old_count += 1
        except Exception:
            continue

        if old_count > 0:
            bucket_stats.append({
                'bucket': bucket_name,
                'old_objects_count': old_count
            })
            total_old += old_count

    return {
        'total_old_objects': total_old,
        'total_buckets_with_old_data': len(bucket_stats),
        'buckets': bucket_stats
    }


# Main API endpoint: GET /api/costs?days=7
@app.route('/api/costs')
def get_costs():
    try:
        # Get number of days from query parameter (default: 7)
        days = int(request.args.get('days', 7))

        # Get cost breakdown
        cost_data = get_cost_data(days)

        # Get underutilized EC2 instances (safe fallback if fails)
        try:
            instance_data = get_underutilized_instances()
        except Exception as e:
            logger.error(f"Instance check failed: {e}")
            instance_data = {'total_running': 0, 'underutilized_count': 0, 'underutilized_instances': [], 'error': str(e)}

        # Get unused EBS volumes (safe fallback if fails)
        try:
            volume_data = get_unused_volumes()
        except Exception as e:
            logger.error(f"Volume check failed: {e}")
            volume_data = {'unused_count': 0, 'total_wasted_gb': 0, 'unused_volumes': [], 'error': str(e)}

        # Get old S3 objects (safe fallback if fails)
        try:
            s3_data = get_old_s3_objects()
        except Exception as e:
            logger.error(f"S3 check failed: {e}")
            s3_data = {'total_old_objects': 0, 'buckets': [], 'error': str(e)}

        # Combine all data into single report
        report = {
            **cost_data,
            'instances': instance_data,
            'volumes': volume_data,
            's3_old_objects': s3_data
        }

        logger.info(f"Full report generated: ${cost_data['total_cost']:.2f}")
        return jsonify(report)

    except Exception as e:
        logger.error(f"Error: {str(e)}")
        return jsonify({'error': str(e)}), 500


# Health check endpoint
@app.route('/health')
def health():
    return jsonify({'status': 'healthy'})


# Start Flask server
if __name__ == '__main__':
    logger.info("Starting AWS Cost API on port 5000...")
    app.run(host='0.0.0.0', port=5000)
