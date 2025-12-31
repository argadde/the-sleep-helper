import json
import boto3
import time
from decimal import Decimal

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table('SleepData')

def lambda_handler(event, context):
    try:
        payload_str = event.get('payload', None)
        if payload_str:
            payload = json.loads(payload_str)
        else:
            payload = event

        print(f"Received payload: {payload}")

        timestamp = int(time.time())
        rounded_ts = str((timestamp // 30) * 30)

        existing_item = table.get_item(Key={'timestamp': rounded_ts}).get('Item', {})

        def dec(x):
            return Decimal(str(x)) if isinstance(x, (float, int)) else x

        combined = dict(existing_item)

        if "bpm" in payload:
            user_data = {
                'bpm': dec(payload.get('bpm', 0)),
                'min': dec(payload.get('min', 0)),
                'max': dec(payload.get('max', 0)),
                'samples': dec(payload.get('samples', 0)),
                'ax': dec(payload.get('ax', 0)),
                'ay': dec(payload.get('ay', 0)),
                'az': dec(payload.get('az', 0))
            }
            combined.update(user_data)

        elif "avg_temp" in payload:
            env_data = {
                'avg_temp': dec(payload.get('avg_temp', 0)),
                'min_temp': dec(payload.get('min_temp', 0)),
                'max_temp': dec(payload.get('max_temp', 0)),
                'avg_hum': dec(payload.get('avg_hum', 0)),
                'min_hum': dec(payload.get('min_hum', 0)),
                'max_hum': dec(payload.get('max_hum', 0)),
                'avg_sound': dec(payload.get('avg_sound', 0)),
                'min_sound': dec(payload.get('min_sound', 0)),
                'max_sound': dec(payload.get('max_sound', 0)),
                'avg_lux': dec(payload.get('avg_lux', 0)),
                'min_lux': dec(payload.get('min_lux', 0)),
                'max_lux': dec(payload.get('max_lux', 0)),
                'sound_level': payload.get('sound_level', ''),
                'light_condition': payload.get('light_condition', '')
            }
            combined.update(env_data)

        else:
            print("Unknown payload format.")
            return {
                'statusCode': 400,
                'body': json.dumps('Unknown payload format')
            }

        combined['timestamp'] = rounded_ts

        table.put_item(Item=combined)
        print(f"Inserted/Updated combined item: {combined}")

        return {
            'statusCode': 200,
            'body': json.dumps('Success')
        }

    except Exception as e:
        print(f"Error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps(str(e))
        }
