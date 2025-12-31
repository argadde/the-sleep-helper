import streamlit as st
import pandas as pd
import plotly.express as px
import boto3
from streamlit_option_menu import option_menu
from streamlit_autorefresh import st_autorefresh
from datetime import datetime

REGION = "us-east-1"
TABLE_NAME = "SleepData"
REFRESH_INTERVAL_MS = 15000

NUMERIC_COLUMNS = [
    'max_lux', 'avg_hum', 'avg_temp', 'min_lux', 'avg_lux',
    'max_sound', 'min_sound', 'min_temp', 'ax', 'ay', 'az',
    'max_temp', 'avg_sound', 'min_hum', 'bpm', "predicted_sleep_score"
]

def get_dynamodb_data():
    dynamodb = boto3.resource('dynamodb', region_name=REGION)
    table = dynamodb.Table(TABLE_NAME)
    
    items = []
    response = table.scan()
    items.extend(response['Items'])
    while 'LastEvaluatedKey' in response:
        response = table.scan(ExclusiveStartKey=response['LastEvaluatedKey'])
        items.extend(response['Items'])

    df = pd.DataFrame(items)

    for col in NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')

    if 'timestamp' in df.columns:
        df['timestamp'] = pd.to_datetime(df['timestamp'].astype(float), unit='s')
        df = df.sort_values(by='timestamp')
    
    return df


def auto_scale_chart(fig, df, x_col, y_col):
    if not df.empty and x_col in df.columns and y_col in df.columns:
        df_nonnull = df.dropna(subset=[y_col])
        if not df_nonnull.empty:
            x_min, x_max = df_nonnull[x_col].min(), df_nonnull[x_col].max()
            fig.update_xaxes(range=[x_min, x_max])

            y_min, y_max = df_nonnull[y_col].min(), df_nonnull[y_col].max()
            padding = 0.05 * (y_max - y_min) if y_max != y_min else 1
            fig.update_yaxes(range=[y_min - padding, y_max + padding])
    return fig


def plot_dashboard(df):
    st.markdown("### 📊 Average Metrics Over Time")
    c1, c2 = st.columns(2)
    c3, c4 = st.columns(2)
    c5, _ = st.columns(2)

    with c1:
        if 'avg_temp' in df.columns:
            sub_df = df.dropna(subset=['avg_temp'])
            if not sub_df.empty:
                fig = px.line(sub_df, x='timestamp', y='avg_temp', title='🌡️ Average Temperature (°C) Over Time')
                fig = auto_scale_chart(fig, sub_df, 'timestamp', 'avg_temp')
                st.plotly_chart(fig, use_container_width=True)

    with c2:
        if 'avg_hum' in df.columns:
            sub_df = df.dropna(subset=['avg_hum'])
            if not sub_df.empty:
                fig = px.line(sub_df, x='timestamp', y='avg_hum', title='💧 Average Humidity (%) Over Time')
                fig = auto_scale_chart(fig, sub_df, 'timestamp', 'avg_hum')
                st.plotly_chart(fig, use_container_width=True)

    with c3:
        if 'avg_lux' in df.columns:
            sub_df = df.dropna(subset=['avg_lux'])
            if not sub_df.empty:
                fig = px.line(sub_df, x='timestamp', y='avg_lux', title='💡 Average Light (Lux) Over Time')
                fig = auto_scale_chart(fig, sub_df, 'timestamp', 'avg_lux')
                st.plotly_chart(fig, use_container_width=True)

    with c4:
        if 'avg_sound' in df.columns:
            sub_df = df.dropna(subset=['avg_sound'])
            if not sub_df.empty:
                fig = px.line(sub_df, x='timestamp', y='avg_sound', title='🔊 Average Sound Level Over Time')
                fig = auto_scale_chart(fig, sub_df, 'timestamp', 'avg_sound')
                st.plotly_chart(fig, use_container_width=True)

    with c5:
        if 'bpm' in df.columns:
            sub_df = df.dropna(subset=['bpm'])
            if not sub_df.empty:
                fig = px.line(sub_df, x='timestamp', y='bpm', title='❤️ Heart Rate (BPM) Over Time')
                fig = auto_scale_chart(fig, sub_df, 'timestamp', 'bpm')
                st.plotly_chart(fig, use_container_width=True)


def display_latest_metrics(df):
    if df.empty:
        return
    latest = df.dropna(subset=['bpm', 'avg_hum', 'avg_temp', 'avg_lux', 'avg_sound', 'ax', 'ay', 'az', 'predicted_sleep_score']).tail(1)
    if latest.empty:
        latest = df.tail(1)

    c1, c2, c3, c4, c5, c6, c7, c8 = st.columns(8)
    c1.metric("❤️ BPM", latest['bpm'].values[0] if 'bpm' in latest.columns else "N/A")
    c2.metric("🌡️ Temperature", latest['avg_temp'].values[0] if 'avg_temp' in latest.columns else "N/A")
    c3.metric("💧 Humidity", latest['avg_hum'].values[0] if 'avg_hum' in latest.columns else "N/A")
    c4.metric("💡 Light", latest['avg_lux'].values[0] if 'avg_lux' in latest.columns else "N/A")
    c5.metric("🔊 Sound", latest['avg_sound'].values[0] if 'avg_sound' in latest.columns else "N/A")
    c6.metric("📏 Movement (ax,ay,az)", 
              f"{latest['ax'].values[0]:.2f},{latest['ay'].values[0]:.2f},{latest['az'].values[0]:.2f}" 
              if all(col in latest.columns for col in ['ax','ay','az']) else "N/A")
    c7.metric("💤 Sleep Score", latest['predicted_sleep_score'].values[0] if 'predicted_sleep_score' in latest.columns else "N/A")
    c8.metric("🛌 Sleep Stage", latest['sleep_stage'].values[0] if 'sleep_stage' in latest.columns else "N/A")

st.set_page_config(page_title="Sleep Data Dashboard", layout="wide")
st_autorefresh(interval=REFRESH_INTERVAL_MS, key="datarefresh")

with st.sidebar:
    selected = option_menu(
        menu_title="Main Menu",
        options=["Home", "Warehouse", "Contact Us"],
        icons=["house", "database", "envelope"],
        menu_icon="cast",
        default_index=0,
    )

if selected == "Home":
    st.header("🛌 Sleep Data Live Dashboard")
    try:
        df = get_dynamodb_data()
        display_latest_metrics(df)
        st.dataframe(df)
        plot_dashboard(df)
    except Exception as e:
        st.error(f"Error fetching data from DynamoDB: {e}")

if selected == "Warehouse":
    st.header("📦 Raw DynamoDB Table Data")
    try:
        df = get_dynamodb_data()
        st.dataframe(df)
    except Exception as e:
        st.error(f"Error fetching data: {e}")

if selected == "Contact Us":
    st.header("📬 Contact Us")
    st.markdown("""
    - **Email:** argadde@gmail.com  
    - **GitHub:** [repo link](https://github.com/argadde/the-sleep-helper)
    """)
