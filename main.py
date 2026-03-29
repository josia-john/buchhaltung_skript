from google import genai
from google.genai import types
from pypdf import PdfReader
import pandas as pd
import json
import argparse
import re
import time

prompt = ""

def extract_fields_from_receipt_ocr(ocr):
    with open("apikey", "r", encoding="utf-8") as f:
        api_key = f.read().strip()

    client = genai.Client(api_key=api_key)


    for attempt in range(5):
        try:
            response = client.models.generate_content(
                model="gemini-2.5-flash-lite",
                contents=prompt + ocr,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema={
                        "type": "object",
                        "properties": {
                            "date": {
                                "type": "string",
                                "description": "Date of the receipt in ISO format (YYYY-MM-DD)"
                            },
                            "total": {
                                "type": "number",
                                "description": "Total amount paid"
                            },
                            "category": {
                                "type": "string",
                                "description": "Category of the expense (as described in prompt)"
                            },
                            "description": {
                                "type": "string",
                                "description": "Short description of the purchase"
                            }
                        },
                        "required": ["date", "total", "category", "description"]
                    }
                )
            )
            result = json.loads(response.text)
            result["description"] = " ".join(result["description"].split())
            return result


        except Exception as e:
            print("failed with", e)
            if attempt < 4:
                print("retrying in", 2**attempt)
                time.sleep(2**attempt)
            else: print("giving up")

def read_pdf(path):
    reader = PdfReader(path)
    receipts = reader.pages

    receipts_parsed = []

    for i, receipt in enumerate(receipts):
        print("sending receipt Nr.",i,"out of",len(receipts),"to be read.")
        text = receipt.extract_text()
        text = re.sub(r'[\t\r\f\v]+', ' ', text)
        text = re.sub(r' {2,}', ' ', text)
        text = re.sub(r'\s*\n\s*', ' ', text).strip()
        fields = extract_fields_from_receipt_ocr(text)
        # print(fields)
        receipts_parsed.append(fields)

    reader.close()

    df = pd.DataFrame(receipts_parsed)
    df["date"] = pd.to_datetime(df["date"], format="%Y-%m-%d", errors="coerce")
    df["total"] = pd.to_numeric(df["total"], errors="coerce")
    df["amount_cents"] = (df["total"] * 100).round().astype("Int64")
    df["date_iso"] = df["date"].dt.strftime("%Y-%m-%d")
    df["match_index"] = df.groupby(["date_iso", "amount_cents"]).cumcount()
    return df


def read_bank_statement(path):
    bank_df = pd.read_csv(
        path,
        sep=";",
        quotechar='"',
        dtype=str
    )

    bank_df["Date"] = pd.to_datetime(bank_df["Value date"], format="%d.%m.%Y", errors="coerce") \
        .combine_first(pd.to_datetime(bank_df["Date"], format="%d.%m.%Y", errors="coerce"))
    bank_df["Debit CHF"] = pd.to_numeric(bank_df["Debit CHF"], errors="coerce").fillna(0)
    bank_df["Credit CHF"] = pd.to_numeric(bank_df["Credit CHF"], errors="coerce").fillna(0)

    bank_df["amount"] = bank_df["Debit CHF"].where(bank_df["Debit CHF"] > 0, bank_df["Credit CHF"])
    bank_df["amount_cents"] = (bank_df["amount"] * 100).round().astype("Int64")
    bank_df["date_iso"] = bank_df["Date"].dt.strftime("%Y-%m-%d")
    bank_df["match_index"] = bank_df.groupby(["date_iso", "amount_cents"]).cumcount()

    return bank_df


def merge(receipts_path, bankstatement_path):
    receipts = read_pdf(receipts_path)
    bankstatement = read_bank_statement(bankstatement_path)

    merged = bankstatement.merge(
        receipts,
        how="left",
        on=["date_iso", "amount_cents", "match_index"],
        suffixes=("_bank", "_receipt")
    )

    merged["Date"] = merged["Date"].dt.strftime("%Y-%m-%d")
    return merged


def main():
    global prompt

    parser = argparse.ArgumentParser(
        description="Merge bank statement CSV with receipt PDF data."
    )
    parser.add_argument("-p", "--prompt", type=str, default="prompt.txt", help="Path to apikey file (default: %(default)s)")
    parser.add_argument("-a", "--apikey", type=str, default="apikey", help="Path to prompt file (default: %(default)s)")
    parser.add_argument("bankstatement_csv", help="Path to the bank statement CSV file")
    parser.add_argument("receipts_pdf", help="Path to the receipts PDF file")
    parser.add_argument("output_csv", help="Path to the output CSV file")
    args = parser.parse_args()

    with open("prompt.txt", "r", encoding="utf-8") as f:
        prompt = f.read()

    merged = merge(args.receipts_pdf, args.bankstatement_csv)
    merged["payment method"] = "creditcard"
    merged.to_csv(args.output_csv, sep=";", index=False)

    print(f"Saved merged output to {args.output_csv}")


if __name__ == "__main__":
    main()