import pandas as pd

df = pd.read_excel("employee_availability_2weeks.xlsx", engine="openpyxl")
print(df.head(10))
