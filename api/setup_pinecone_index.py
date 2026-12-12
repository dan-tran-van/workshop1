"""Create the Pinecone serverless index used for review embeddings, if it does not exist yet."""

import argparse
import os
import sys
from typing import List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pinecone import Pinecone, ServerlessSpec

from app.config import settings

# Output dimensions of the OpenAI embedding models this app can be configured with.
MODEL_DIMENSIONS = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dimension", type=int, default=None, help="Override the embedding dimension.")
    parser.add_argument("--cloud", default="aws", help="Serverless cloud (default: aws).")
    parser.add_argument("--region", default="us-east-1", help="Serverless region (default: us-east-1, free tier).")
    args = parser.parse_args(argv)

    api_key = settings.PINECONE_API_KEY.strip()
    index_name = settings.PINECONE_INDEX_NAME.strip()
    if not api_key or not index_name:
        print("Error: set PINECONE_API_KEY and PINECONE_INDEX_NAME in .env first.", file=sys.stderr)
        return 1

    model = settings.OPENAI_EMBEDDING_MODEL.strip()
    dimension = args.dimension or MODEL_DIMENSIONS.get(model)
    if dimension is None:
        print(f"Error: unknown dimension for model '{model}'; pass --dimension.", file=sys.stderr)
        return 1

    pc = Pinecone(api_key=api_key)
    if pc.has_index(index_name):
        description = pc.describe_index(index_name)
        print(
            f"Index '{index_name}' already exists "
            f"(dimension={description.dimension}, metric={description.metric})."
        )
        if description.dimension != dimension or description.metric != "cosine":
            print(
                f"Error: model '{model}' needs dimension={dimension}, metric=cosine. "
                "Use another PINECONE_INDEX_NAME or delete this index.",
                file=sys.stderr,
            )
            return 1
        return 0

    pc.create_index(
        name=index_name,
        dimension=dimension,
        metric="cosine",
        spec=ServerlessSpec(cloud=args.cloud, region=args.region),
    )
    print(f"Created index '{index_name}' (dimension={dimension}, metric=cosine, {args.cloud}/{args.region}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
