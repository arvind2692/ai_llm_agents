import boto3
import json
from datetime import datetime, timedelta

ec2 = boto3.client('ec2', region_name='us-west-2')
s3 = boto3.client('s3', region_name='us-west-2')
ce = boto3.client('ce', region_name='us-east-1')


def ec2_health_check(auto_fix='false'):
    result = ec2.describe_instances()
    running, stopped = [], []

    for res in result['Reservations']:
        for inst in res['Instances']:
            name = next((t['Value'] for t in inst.get('Tags', []) if t['Key'] == 'Name'), 'No Name')
            info = {'id': inst['InstanceId'], 'name': name, 'type': inst['InstanceType'],
                    'state': inst['State']['Name'], 'ip': inst.get('PublicIpAddress', 'N/A')}
            if inst['State']['Name'] == 'running':
                running.append(info)
            elif inst['State']['Name'] == 'stopped':
                stopped.append(info)

    fixed = []
    if auto_fix.lower() == 'true' and stopped:
        for inst in stopped:
            try:
                ec2.start_instances(InstanceIds=[inst['id']])
                inst['action'] = 'STARTING'
                fixed.append(inst)
            except Exception as e:
                inst['action'] = f'FAILED: {str(e)}'
                fixed.append(inst)

    return {'running': len(running), 'stopped': len(stopped),
            'stopped_instances': stopped[:10], 'fixed': fixed, 'running_instances': running[:10]}


def start_ec2_instance(instance_id):
    """Start a specific EC2 instance by ID"""
    try:
        ec2.start_instances(InstanceIds=[instance_id])
        
        # Get instance details
        inst = ec2.describe_instances(InstanceIds=[instance_id])['Reservations'][0]['Instances'][0]
        name = next((t['Value'] for t in inst.get('Tags', []) if t['Key'] == 'Name'), 'No Name')
        
        return {
            'action': 'started',
            'instance_id': instance_id,
            'name': name,
            'type': inst['InstanceType'],
            'status': 'starting'
        }
    except Exception as e:
        return {'action': 'start_failed', 'instance_id': instance_id, 'error': str(e)}


def find_waste():
    vols = ec2.describe_volumes(Filters=[{'Name': 'status', 'Values': ['available']}])
    unused = []
    monthly_waste = 0
    for v in vols['Volumes']:
        cost_per_gb = {'gp2': 0.10, 'gp3': 0.08, 'io1': 0.125, 'st1': 0.045, 'sc1': 0.015}.get(v['VolumeType'], 0.10)
        cost = round(v['Size'] * cost_per_gb, 2)
        monthly_waste += cost
        unused.append({'volume_id': v['VolumeId'], 'size_gb': v['Size'],
                       'type': v['VolumeType'], 'monthly_cost': cost})
    return {'unused_count': len(unused), 'monthly_waste_usd': round(monthly_waste, 2),
            'yearly_waste_usd': round(monthly_waste * 12, 2), 'volumes': unused[:15]}


def delete_volume(volume_id):
    ec2.delete_volume(VolumeId=volume_id)
    return {'action': 'deleted', 'volume_id': volume_id, 'status': 'success'}


def cost_advisor():
    end = datetime.now().strftime('%Y-%m-%d')
    start = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')
    resp = ce.get_cost_and_usage(
        TimePeriod={'Start': start, 'End': end}, Granularity='DAILY',
        Metrics=['UnblendedCost'], GroupBy=[{'Type': 'DIMENSION', 'Key': 'SERVICE'}]
    )
    total = 0
    services = {}
    for day in resp['ResultsByTime']:
        for g in day['Groups']:
            amt = float(g['Metrics']['UnblendedCost']['Amount'])
            total += amt
            services[g['Keys'][0]] = services.get(g['Keys'][0], 0) + amt
    top = sorted(services.items(), key=lambda x: x[1], reverse=True)
    return {'period': f'{start} to {end}', 'total_7day_usd': round(total, 2),
            'monthly_estimate_usd': round(total * 4.3, 2),
            'top_services': [{'service': s, 'cost': round(c, 4)} for s, c in top[:8] if c > 0.001]}


def list_s3_buckets():
    buckets = s3.list_buckets().get('Buckets', [])
    result = []
    for b in buckets:
        try:
            objects = s3.list_objects_v2(Bucket=b['Name'], MaxKeys=1)
            count = objects.get('KeyCount', 0)
            is_empty = count == 0
        except Exception:
            is_empty = 'unknown'
        result.append({'name': b['Name'], 'created': b['CreationDate'].strftime('%Y-%m-%d'), 'is_empty': is_empty})
    return {'total_buckets': len(result), 'buckets': result}


def empty_s3_bucket(bucket_name):
    """Delete all objects, versions, and delete markers from a bucket"""
    deleted_count = 0
    
    # Delete current objects
    paginator = s3.get_paginator('list_objects_v2')
    for page in paginator.paginate(Bucket=bucket_name):
        objects = page.get('Contents', [])
        if objects:
            s3.delete_objects(
                Bucket=bucket_name,
                Delete={'Objects': [{'Key': obj['Key']} for obj in objects]}
            )
            deleted_count += len(objects)
    
    # Delete all versions and delete markers (if versioning was ever enabled)
    try:
        version_paginator = s3.get_paginator('list_object_versions')
        for page in version_paginator.paginate(Bucket=bucket_name):
            # Delete old versions
            versions = page.get('Versions', [])
            if versions:
                s3.delete_objects(
                    Bucket=bucket_name,
                    Delete={'Objects': [{'Key': v['Key'], 'VersionId': v['VersionId']} for v in versions]}
                )
                deleted_count += len(versions)
            
            # Delete delete markers
            markers = page.get('DeleteMarkers', [])
            if markers:
                s3.delete_objects(
                    Bucket=bucket_name,
                    Delete={'Objects': [{'Key': m['Key'], 'VersionId': m['VersionId']} for m in markers]}
                )
                deleted_count += len(markers)
    except Exception:
        pass  # Bucket never had versioning, skip
    
    return {'action': 'emptied', 'bucket': bucket_name, 'objects_deleted': deleted_count}


def delete_s3_bucket(bucket_name):
    try:
        empty_result = empty_s3_bucket(bucket_name)
        s3.delete_bucket(Bucket=bucket_name)
        return {'action': 'deleted', 'bucket': bucket_name,
                'objects_cleaned': empty_result['objects_deleted'], 'status': 'success'}
    except Exception as e:
        return {'action': 'delete_failed', 'bucket': bucket_name, 'error': str(e)}


def check_security_groups():
    sgs = ec2.describe_security_groups()['SecurityGroups']
    risky = []
    for sg in sgs:
        for rule in sg.get('IpPermissions', []):
            for ip in rule.get('IpRanges', []):
                if ip.get('CidrIp') == '0.0.0.0/0':
                    risky.append({'sg_id': sg['GroupId'], 'sg_name': sg['GroupName'],
                                  'port': rule.get('FromPort', 'All'), 'protocol': rule.get('IpProtocol', 'all')})
    return {'total_risky_rules': len(risky), 'risky_groups': risky[:20]}


def list_vpcs():
    vpcs = ec2.describe_vpcs()['Vpcs']
    result = []
    for v in vpcs:
        name = next((t['Value'] for t in v.get('Tags', []) if t['Key'] == 'Name'), 'No Name')
        subnets = ec2.describe_subnets(Filters=[{'Name': 'vpc-id', 'Values': [v['VpcId']]}])['Subnets']
        igws = ec2.describe_internet_gateways(
            Filters=[{'Name': 'attachment.vpc-id', 'Values': [v['VpcId']]}])['InternetGateways']
        result.append({
            'vpc_id': v['VpcId'], 'name': name, 'cidr': v['CidrBlock'],
            'state': v['State'], 'is_default': v.get('IsDefault', False),
            'subnets': len(subnets), 'internet_gateways': len(igws)
        })
    return {'total_vpcs': len(result), 'vpcs': result}


def create_vpc(vpc_name, cidr='10.0.0.0/16'):
    vpc = ec2.create_vpc(CidrBlock=cidr)
    vpc_id = vpc['Vpc']['VpcId']
    ec2.get_waiter('vpc_available').wait(VpcIds=[vpc_id])
    ec2.create_tags(Resources=[vpc_id], Tags=[{'Key': 'Name', 'Value': vpc_name}])
    ec2.modify_vpc_attribute(VpcId=vpc_id, EnableDnsSupport={'Value': True})
    ec2.modify_vpc_attribute(VpcId=vpc_id, EnableDnsHostnames={'Value': True})

    pub_subnet = ec2.create_subnet(VpcId=vpc_id, CidrBlock='10.0.1.0/24', AvailabilityZone='us-west-2a')
    pub_id = pub_subnet['Subnet']['SubnetId']
    ec2.create_tags(Resources=[pub_id], Tags=[{'Key': 'Name', 'Value': f'{vpc_name}-public'}])

    priv_subnet = ec2.create_subnet(VpcId=vpc_id, CidrBlock='10.0.2.0/24', AvailabilityZone='us-west-2b')
    priv_id = priv_subnet['Subnet']['SubnetId']
    ec2.create_tags(Resources=[priv_id], Tags=[{'Key': 'Name', 'Value': f'{vpc_name}-private'}])

    igw = ec2.create_internet_gateway()
    igw_id = igw['InternetGateway']['InternetGatewayId']
    ec2.attach_internet_gateway(InternetGatewayId=igw_id, VpcId=vpc_id)
    ec2.create_tags(Resources=[igw_id], Tags=[{'Key': 'Name', 'Value': f'{vpc_name}-igw'}])

    rtb = ec2.create_route_table(VpcId=vpc_id)
    rtb_id = rtb['RouteTable']['RouteTableId']
    ec2.create_route(RouteTableId=rtb_id, DestinationCidrBlock='0.0.0.0/0', GatewayId=igw_id)
    ec2.associate_route_table(RouteTableId=rtb_id, SubnetId=pub_id)
    ec2.create_tags(Resources=[rtb_id], Tags=[{'Key': 'Name', 'Value': f'{vpc_name}-public-rt'}])

    return {
        'action': 'created', 'vpc_id': vpc_id, 'vpc_name': vpc_name, 'cidr': cidr,
        'public_subnet': pub_id, 'private_subnet': priv_id,
        'internet_gateway': igw_id, 'route_table': rtb_id,
        'status': 'success'
    }


def delete_vpc(vpc_id):
    try:
        igws = ec2.describe_internet_gateways(
            Filters=[{'Name': 'attachment.vpc-id', 'Values': [vpc_id]}])['InternetGateways']
        for igw in igws:
            ec2.detach_internet_gateway(InternetGatewayId=igw['InternetGatewayId'], VpcId=vpc_id)
            ec2.delete_internet_gateway(InternetGatewayId=igw['InternetGatewayId'])

        subnets = ec2.describe_subnets(Filters=[{'Name': 'vpc-id', 'Values': [vpc_id]}])['Subnets']
        for sub in subnets:
            ec2.delete_subnet(SubnetId=sub['SubnetId'])

        rtbs = ec2.describe_route_tables(
            Filters=[{'Name': 'vpc-id', 'Values': [vpc_id]}])['RouteTables']
        for rt in rtbs:
            if not any(a.get('Main', False) for a in rt.get('Associations', [])):
                for assoc in rt.get('Associations', []):
                    if not assoc.get('Main', False):
                        ec2.disassociate_route_table(AssociationId=assoc['RouteTableAssociationId'])
                ec2.delete_route_table(RouteTableId=rt['RouteTableId'])

        ec2.delete_vpc(VpcId=vpc_id)
        return {'action': 'deleted', 'vpc_id': vpc_id, 'status': 'success'}
    except Exception as e:
        return {'action': 'delete_failed', 'vpc_id': vpc_id, 'error': str(e)}


def lambda_handler(event, context):
    api_path = event.get('apiPath', '')
    parameters = {p['name']: p['value'] for p in event.get('parameters', [])}

    routes = {
        '/health-check': lambda: ec2_health_check(parameters.get('auto_fix', 'false')),
        '/start-instance': lambda: start_ec2_instance(parameters.get('instance_id', '')),
        '/find-waste': find_waste,
        '/delete-volume': lambda: delete_volume(parameters.get('volume_id', '')),
        '/cost-advisor': cost_advisor,
        '/s3/list': list_s3_buckets,
        '/s3/empty': lambda: empty_s3_bucket(parameters.get('bucket_name', '')),
        '/s3/delete': lambda: delete_s3_bucket(parameters.get('bucket_name', '')),
        '/security/check': check_security_groups,
        '/vpc/list': list_vpcs,
        '/vpc/create': lambda: create_vpc(parameters.get('vpc_name', 'agent-vpc'), parameters.get('cidr', '10.0.0.0/16')),
        '/vpc/delete': lambda: delete_vpc(parameters.get('vpc_id', '')),
    }

    result = routes.get(api_path, lambda: {'error': f'Unknown: {api_path}'})()

    return {
        'messageVersion': '1.0',
        'response': {
            'actionGroup': event.get('actionGroup', ''),
            'apiPath': api_path,
            'httpMethod': event.get('httpMethod', 'GET'),
            'httpStatusCode': 200,
            'responseBody': {'application/json': {'body': json.dumps(result, default=str)}}
        }
    }
